use crate::data::Data;
use crate::eval_data;
use crate::lang::{Expr, Function, Op, Prim, Program, Type};
use crate::report::{Failure, Outcome, issue, json, site_fields};
use crate::resources::{self, HostConfig, PreparedHost, ResourceRuntime};
use crate::value::Value;

pub const MAX_EVENTS: usize = 1024;

#[derive(Debug)]
pub struct Execution {
    pub value: Value,
    pub steps: u32,
}

struct Frame {
    id: usize,
    locals: Vec<Value>,
}

impl Frame {
    fn new(id: usize, function: &Function, mut locals: Vec<Value>) -> Self {
        debug_assert_eq!(locals.len(), function.sig.params.len());
        locals.resize(function.slots.len(), Value::Unit);
        Self { id, locals }
    }

    fn check_exit(&self, p: &Program) {
        let params = p.functions[self.id].sig.params.len();
        debug_assert!(
            self.locals[params..]
                .iter()
                .all(|v| matches!(v, Value::Unit))
        );
    }
}

// Only the taken branch gets a Visit. Call frames and loop continuations live on the
// heap in the reference tool, independently of the depth of the native thread stack.
enum Action<'a> {
    Visit(&'a Expr),
    Apply(&'a Expr),
    Return(&'a Expr),
    Bind(usize),
    // Cleanup (binding release and managed file close) is bookkeeping and costs 0 steps.
    Release(usize, bool),
    OpenFile(&'a Expr, usize, bool),
    CloseFile(usize, bool),
    Select(&'a Expr),
    BeginFold(&'a Expr),
    Step(&'a Expr, u32, u32),
}

enum Event<'a> {
    Enter,
    Iteration(u32),
    Call(&'a str),
    Return(&'a str),
    Branch(u16),
}

fn record(
    log: &mut Option<&mut Vec<String>>,
    symbol: &str,
    node: &Expr,
    step: u32,
    event: Event<'_>,
) {
    let Some(log) = log else { return };
    if log.len() == MAX_EVENTS {
        log.push(r#"{"event":"truncated"}"#.to_string());
    } else if log.len() < MAX_EVENTS {
        let event = match event {
            Event::Iteration(i) => format!(r#""event":"iteration","index":{i}"#),
            Event::Call(to) => format!(r#""event":"call","callee":{}"#, json(to)),
            Event::Return(from) => format!(r#""event":"return","callee":{}"#, json(from)),
            Event::Branch(i) => format!(r#""event":"branch","argument":{i}"#),
            Event::Enter => r#""event":"enter""#.to_string(),
        };
        log.push(format!(
            r#"{{{event},"steps":{step},"symbol":{},{}}}"#,
            json(symbol),
            site_fields(&node.site)
        ));
    }
}

fn failure(code: &'static str, message: &str, symbol: &str, node: &Expr, steps: u32) -> Failure {
    let mut error = issue(code, "eval", message).in_node(symbol, &node.site);
    error.steps = Some(steps);
    error
}

fn take(stack: &mut Vec<Value>) -> Value {
    stack.pop().expect("checked value stack")
}

fn primitive(op: Prim, ty: &Type, stack: &mut Vec<Value>) -> Result<Value, &'static str> {
    match op {
        Prim::Len => Ok(Value::Word(eval_data::len(take(stack)))),
        Prim::At => {
            let index = take(stack).number();
            Ok(eval_data::at(take(stack), index))
        }
        Prim::Widen => Ok(Value::Word(take(stack).number())),
        Prim::Eq => {
            let b = take(stack);
            Ok(Value::Bool(take(stack) == b))
        }
        _ => {
            let rhs = take(stack);
            let lhs = take(stack);
            if matches!(lhs, Value::Float(_) | Value::Signed(_)) {
                return eval_data::number(op, lhs, rhs);
            }
            let b = rhs.number();
            let a = lhs.number();
            let n = match op {
                Prim::Lt => return Ok(Value::Bool(a < b)),
                Prim::Add => a.checked_add(b),
                Prim::Sub => a.checked_sub(b),
                Prim::Mul => a.checked_mul(b),
                Prim::Div => Some(a.checked_div(b).ok_or("trap.divide_zero")?),
                Prim::Rem => Some(a.checked_rem(b).ok_or("trap.divide_zero")?),
                Prim::WrapAdd => {
                    let wrapped = a.wrapping_add(b);
                    Some(if *ty == Type::U8 {
                        wrapped & 255
                    } else {
                        wrapped
                    })
                }
                _ => unreachable!(),
            }
            .ok_or("trap.overflow")?;
            if *ty == Type::U8 {
                Ok(Value::Byte(n.try_into().map_err(|_| "trap.overflow")?))
            } else {
                Ok(Value::Word(n))
            }
        }
    }
}

fn trap_detail(code: &str) -> &'static str {
    match code {
        "trap.divide_zero" => "zero divisor",
        "trap.domain" => "square root requires a nonnegative input",
        "trap.nonfinite" => "non-finite f32 result",
        "trap.capacity" => "result exceeds 255 UTF-8 bytes",
        _ => "numeric result out of range",
    }
}

#[cfg(test)]
pub fn run(
    program: &Program,
    entry: usize,
    inputs: Vec<Value>,
    fuel: u32,
    trace: Option<&mut Vec<String>>,
) -> Outcome<Execution> {
    observed_with(
        program,
        entry,
        inputs,
        fuel,
        trace,
        None,
        &HostConfig::default(),
        None,
    )
}

pub fn run_with(
    program: &Program,
    entry: usize,
    inputs: Vec<Value>,
    fuel: u32,
    trace: Option<&mut Vec<String>>,
    host: &HostConfig,
    resource_log: Option<&mut Vec<String>>,
) -> Outcome<Execution> {
    observed_with(
        program,
        entry,
        inputs,
        fuel,
        trace,
        None,
        host,
        resource_log,
    )
}

pub struct Coverage<'a> {
    pub function: usize,
    pub path: &'a [u16],
    pub reached: bool,
}

#[allow(clippy::too_many_arguments)]
pub fn observed_with(
    program: &Program,
    entry: usize,
    inputs: Vec<Value>,
    fuel: u32,
    trace: Option<&mut Vec<String>>,
    coverage: Option<&mut Coverage<'_>>,
    host: &HostConfig,
    resource_log: Option<&mut Vec<String>>,
) -> Outcome<Execution> {
    let prepared = PreparedHost::from_config(host)?;
    observed_prepared(
        program,
        entry,
        inputs,
        fuel,
        trace,
        coverage,
        &prepared,
        resource_log,
    )
}

#[allow(clippy::too_many_arguments)]
pub fn observed_prepared(
    program: &Program,
    entry: usize,
    inputs: Vec<Value>,
    fuel: u32,
    trace: Option<&mut Vec<String>>,
    coverage: Option<&mut Coverage<'_>>,
    prepared: &PreparedHost,
    resource_log: Option<&mut Vec<String>>,
) -> Outcome<Execution> {
    execute(
        program,
        entry,
        inputs,
        fuel,
        trace,
        coverage,
        prepared,
        resource_log,
    )
    .map_err(|e| {
        if let Some(id) = e.symbol.as_deref().and_then(|s| program.find(s)) {
            program.package.in_function(id, e)
        } else {
            e
        }
    })
}

#[allow(clippy::too_many_arguments)]
fn execute(
    program: &Program,
    entry: usize,
    inputs: Vec<Value>,
    fuel: u32,
    mut trace: Option<&mut Vec<String>>,
    mut coverage: Option<&mut Coverage<'_>>,
    prepared: &PreparedHost,
    mut resource_log: Option<&mut Vec<String>>,
) -> Outcome<Execution> {
    let mut rt = ResourceRuntime::from_prepared(prepared);
    let function = &program.functions[entry];
    let mut frames = vec![Frame::new(entry, function, inputs)];
    let mut actions = vec![Action::Visit(&function.body)];
    let mut values = Vec::new();
    let mut steps = 0;

    let abort = |mut err: Failure, rt: &mut ResourceRuntime, log: &mut Option<&mut Vec<String>>| {
        let ids = rt.aborted_identities();
        if !ids.is_empty() {
            err.aborted_identities = ids;
            rt.supervisor_reclaim_after_abort();
        }
        if let Some(sink) = log.as_mut() {
            sink.extend(std::mem::take(&mut rt.events));
        }
        Err(err)
    };

    while let Some(action) = actions.pop() {
        let frame = frames.last_mut().expect("active function");
        let symbol = &program.functions[frame.id].sig.name.text;
        match action {
            Action::Visit(node) => {
                if steps == fuel {
                    return abort(
                        failure(
                            "L001",
                            "execution budget exhausted before entering this expression",
                            symbol,
                            node,
                            steps,
                        ),
                        &mut rt,
                        &mut resource_log,
                    );
                }
                steps += 1;
                if let Some(c) = coverage.as_mut()
                    && c.function == frame.id
                    && node.site.path == c.path
                {
                    c.reached = true;
                }
                record(&mut trace, symbol, node, steps, Event::Enter);
                let c = &node.children;
                match node.op {
                    Op::Word(n) => values.push(Value::Word(n)),
                    Op::Byte(n) => values.push(Value::Byte(n)),
                    Op::Unit => values.push(Value::Unit),
                    Op::Bool(b) => values.push(Value::Bool(b)),
                    Op::None => values.push(Value::None),
                    Op::Local(slot) | Op::View(slot) => values.push(frame.locals[slot].clone()),
                    Op::Data(Data::Move(from, to, release)) => {
                        frame.locals[to] = std::mem::replace(&mut frame.locals[from], Value::Unit);
                        actions.push(Action::Release(to, release));
                        actions.push(Action::Visit(&c[0]));
                    }
                    Op::Data(Data::Loan(..)) => actions.push(Action::Visit(&c[0])),
                    Op::Data(Data::UsingFile(file_slot, body_is_failure)) => {
                        actions.push(Action::OpenFile(node, file_slot, body_is_failure));
                        actions.push(Action::Visit(&c[0]));
                    }
                    Op::Data(Data::Var(slot) | Data::Own(slot)) => {
                        actions.push(Action::Release(slot, false));
                        actions.push(Action::Visit(&c[1]));
                        actions.push(Action::Bind(slot));
                        actions.push(Action::Visit(&c[0]));
                    }
                    Op::Let(slot, release) => {
                        actions.push(Action::Release(slot, release));
                        actions.push(Action::Visit(&c[1]));
                        actions.push(Action::Bind(slot));
                        actions.push(Action::Visit(&c[0]));
                    }
                    Op::If | Op::Opt(..) | Op::Res(..) | Op::Data(Data::Match) => {
                        actions.push(Action::Select(node));
                        actions.push(Action::Visit(&c[0]));
                    }
                    Op::Fold(..) => {
                        actions.push(Action::BeginFold(node));
                        actions.push(Action::Visit(&c[1]));
                        actions.push(Action::Visit(&c[0]));
                    }
                    Op::Data(_) | Op::Call(_) | Op::Prim(_) | Op::Some | Op::Ok | Op::Err => {
                        actions.push(Action::Apply(node));
                        actions.extend(c.iter().rev().map(Action::Visit));
                    }
                }
            }
            Action::OpenFile(node, file_slot, body_is_failure) => {
                let cap_slot = take(&mut values).number();
                match rt.file_open(cap_slot) {
                    Err(err_idx) => {
                        values.push(Value::Err(
                            resources::io_failure_value(err_idx, None, 0).into(),
                        ));
                    }
                    Ok(fslot) => {
                        frame.locals[file_slot] = Value::File(u64::from(fslot));
                        actions.push(Action::CloseFile(file_slot, body_is_failure));
                        actions.push(Action::Visit(&node.children[1]));
                    }
                }
            }
            Action::CloseFile(file_slot, body_is_failure) => {
                let body_val = take(&mut values);
                let Value::File(fslot) =
                    std::mem::replace(&mut frame.locals[file_slot], Value::Unit)
                else {
                    unreachable!("checked live file handle")
                };
                let close_res = rt.file_close(fslot as u32);
                let outcome = match (body_val, close_res) {
                    (Value::Ok(v), Ok(())) => Value::Ok(v),
                    (Value::Ok(v), Err(c_err)) => {
                        rt.release_value(&v);
                        Value::Err(resources::io_failure_value(c_err, None, 0).into())
                    }
                    (Value::Err(e), Ok(())) => {
                        if body_is_failure {
                            Value::Err(e)
                        } else {
                            let Value::Variant(_, _, p) = *e else {
                                unreachable!("io_error variant")
                            };
                            Value::Err(resources::io_failure_value(p, None, 0).into())
                        }
                    }
                    (Value::Err(e), Err(c_err)) => {
                        if body_is_failure {
                            let Value::Group(_, items) = e.as_ref() else {
                                unreachable!("io_failure struct")
                            };
                            let Value::Variant(_, _, p) = items[0] else {
                                unreachable!("io_failure primary")
                            };
                            let (sec, omit) = match &items[1] {
                                Value::None => (Some(c_err), items[2].number()),
                                Value::Some(existing) => {
                                    let Value::Variant(_, _, s) = **existing else {
                                        unreachable!("io_failure secondary")
                                    };
                                    (Some(s), items[2].number().saturating_add(1))
                                }
                                _ => unreachable!("io_failure secondary option"),
                            };
                            Value::Err(resources::io_failure_value(p, sec, omit).into())
                        } else {
                            let Value::Variant(_, _, p) = *e else {
                                unreachable!("io_error variant")
                            };
                            Value::Err(resources::io_failure_value(p, Some(c_err), 0).into())
                        }
                    }
                    _ => unreachable!("checked using_file body result"),
                };
                values.push(outcome);
            }
            Action::Apply(node) => {
                let result = match node.op {
                    Op::Call(id) => {
                        let callee = &program.functions[id];
                        let args = values.split_off(values.len() - node.children.len());
                        record(
                            &mut trace,
                            symbol,
                            node,
                            steps,
                            Event::Call(&callee.sig.name.text),
                        );
                        frames.push(Frame::new(id, callee, args));
                        actions.push(Action::Return(node));
                        actions.push(Action::Visit(&callee.body));
                        continue;
                    }
                    Op::Data(op) => match eval_data::apply(
                        op,
                        program,
                        frame.id,
                        node,
                        &mut values,
                        &mut frame.locals,
                        &mut rt,
                    ) {
                        Ok(v) => v,
                        Err(code) => {
                            return abort(
                                failure(code, trap_detail(code), symbol, node, steps),
                                &mut rt,
                                &mut resource_log,
                            );
                        }
                    },
                    Op::Some => Value::Some(take(&mut values).into()),
                    Op::Ok => Value::Ok(take(&mut values).into()),
                    Op::Err => Value::Err(take(&mut values).into()),
                    Op::Prim(p) => match primitive(p, &node.ty, &mut values) {
                        Ok(v) => v,
                        Err(code) => {
                            return abort(
                                failure(code, trap_detail(code), symbol, node, steps),
                                &mut rt,
                                &mut resource_log,
                            );
                        }
                    },
                    _ => unreachable!(),
                };
                values.push(result);
            }
            Action::Return(call) => {
                for &slot in &program.functions[frame.id].exit_releases {
                    let old = std::mem::replace(&mut frame.locals[slot], Value::Unit);
                    rt.release_value(&old);
                }
                frame.check_exit(program);
                frames.pop();
                let caller = frames.last().expect("caller awaiting return").id;
                record(
                    &mut trace,
                    &program.functions[caller].sig.name.text,
                    call,
                    steps,
                    Event::Return(symbol),
                );
            }
            Action::Bind(slot) => frame.locals[slot] = take(&mut values),
            Action::Release(slot, owned) => {
                let old = std::mem::replace(&mut frame.locals[slot], Value::Unit);
                if owned {
                    rt.release_value(&old);
                }
            }
            Action::Select(node) => {
                let arm = match (node.op, take(&mut values)) {
                    (Op::Data(Data::Match), Value::Variant(_, _, index)) => 1 + index,
                    (Op::If, Value::Bool(true)) | (Op::Opt(..), Value::None) => 1,
                    (Op::If, Value::Bool(false)) => 2,
                    (Op::Opt(slot, rel), Value::Some(v))
                    | (Op::Res(_, _, slot, rel), Value::Err(v)) => {
                        frame.locals[slot] = std::rc::Rc::unwrap_or_clone(v);
                        actions.push(Action::Release(slot, rel));
                        2
                    }
                    (Op::Res(slot, rel, _, _), Value::Ok(v)) => {
                        frame.locals[slot] = std::rc::Rc::unwrap_or_clone(v);
                        actions.push(Action::Release(slot, rel));
                        1
                    }
                    _ => unreachable!(),
                };
                let selected = &node.children[arm];
                let argument = *selected.site.path.last().expect("branch child position");
                record(&mut trace, symbol, node, steps, Event::Branch(argument));
                actions.push(Action::Visit(selected));
            }
            Action::BeginFold(node) => {
                let seed = take(&mut values);
                let n = take(&mut values).number();
                values.push(seed);
                actions.push(Action::Step(node, 0, n));
            }
            Action::Step(node, index, n) => {
                let Op::Fold(i, a, release) = node.op else {
                    unreachable!()
                };
                if index < n {
                    record(&mut trace, symbol, node, steps, Event::Iteration(index));
                    frame.locals[i] = Value::Word(index);
                    frame.locals[a] = take(&mut values);
                    actions.push(Action::Step(node, index + 1, n));
                    if release {
                        actions.push(Action::Release(a, true));
                    }
                    actions.push(Action::Visit(&node.children[2]));
                } else {
                    frame.locals[i] = Value::Unit;
                    frame.locals[a] = Value::Unit;
                }
            }
        }
    }
    debug_assert_eq!(frames.len(), 1);
    for &slot in &program.functions[frames[0].id].exit_releases {
        let old = std::mem::replace(&mut frames[0].locals[slot], Value::Unit);
        rt.release_value(&old);
    }
    frames[0].check_exit(program);
    debug_assert_eq!(values.len(), 1);
    let value = take(&mut values);
    rt.release_value(&value);
    if let Some(sink) = resource_log.as_mut() {
        sink.extend(std::mem::take(&mut rt.events));
    }
    Ok(Execution { value, steps })
}
