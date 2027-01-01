use crate::data::{Data, MAX_TEXT, Shape, finite};
use crate::lang::{Expr, Prim, Program};
use crate::value::Value;
use std::cmp::Ordering;
use std::rc::Rc;

type ResultValue = Result<Value, &'static str>;

// Compare the exact sum of three descending binary32 squares with a squared
// midpoint. A square needs at most 48 bits, a midpoint square 50. Between
// a and 3a, subtracting a is exact in binary64. The second subtraction is
// within a factor of two. In particular we never discard a tiny tie breaker.
fn compare_norm([a, b, c]: [f64; 3], midpoint: f64) -> Ordering {
    let t = midpoint * midpoint;
    if a > t {
        return Ordering::Greater;
    }
    if 3.0 * a < t {
        return Ordering::Less;
    }
    let d = t - a;
    if b > d {
        return Ordering::Greater;
    }
    if 2.0 * b < d {
        return Ordering::Less;
    }
    c.total_cmp(&(d - b))
}

fn hypot3(inputs: [u32; 3]) -> Result<u32, &'static str> {
    let mut squares = inputs.map(|bits| {
        let v = f64::from(f32::from_bits(bits));
        v * v
    });
    squares.sort_unstable_by(|a, b| b.total_cmp(a));
    let [a, b, c] = squares;
    if a == 0.0 {
        return Ok(0);
    }
    // The binary64 approximation is within one binary32 neighbor. Clamp
    // first, then decide both boundaries exactly, including the one at MAX.
    let candidate = (a + b + c).sqrt().min(f64::from(f32::MAX)) as f32;
    let bits = candidate.to_bits();
    let odd = bits & 1 != 0;
    let next = if candidate == f32::MAX {
        f64::from_bits((1023 + 128) << 52) // 2^128
    } else {
        f64::from(candidate.next_up())
    };
    let upper = compare_norm(squares, (f64::from(candidate) + next) * 0.5);
    if upper.is_gt() || (upper.is_eq() && odd) {
        return if candidate == f32::MAX {
            Err("trap.nonfinite")
        } else {
            Ok(bits + 1)
        };
    }
    let lower = compare_norm(
        squares,
        (f64::from(candidate.next_down()) + f64::from(candidate)) * 0.5,
    );
    Ok(bits - u32::from(lower.is_lt() || (lower.is_eq() && odd)))
}

pub fn number(op: Prim, a: Value, b: Value) -> ResultValue {
    let overflow = "trap.overflow";
    let div_zero = "trap.divide_zero";
    match (a, b) {
        (Value::Signed(a), Value::Signed(b)) => {
            let n = match op {
                Prim::Lt => return Ok(Value::Bool(a < b)),
                Prim::Add => a.checked_add(b),
                Prim::Sub => a.checked_sub(b),
                Prim::Mul => a.checked_mul(b),
                Prim::Div | Prim::Rem if b == 0 => return Err(div_zero),
                Prim::Div => a.checked_div(b),
                Prim::Rem => a.checked_rem(b),
                _ => unreachable!(),
            };
            Ok(Value::Signed(n.ok_or(overflow)?))
        }
        (Value::Float(a), Value::Float(b)) => {
            let (a, b) = (f32::from_bits(a), f32::from_bits(b));
            let n = match op {
                Prim::Lt => return Ok(Value::Bool(a < b)),
                Prim::Add => a + b,
                Prim::Sub => a - b,
                Prim::Mul => a * b,
                Prim::Div if b == 0.0 => return Err(div_zero),
                Prim::Div => a / b,
                _ => unreachable!(),
            };
            finite(n).map(Value::Float)
        }
        _ => unreachable!(),
    }
}

pub fn len(v: Value) -> u32 {
    match v {
        Value::Text(s) => s.len() as u32,
        Value::Array(a) => a.len() as u32,
        Value::Group(_, g) => g.len() as u32,
        _ => unreachable!(),
    }
}

pub fn at(v: Value, index: u32) -> Value {
    let i = index as usize;
    let value = match v {
        Value::Text(s) => s.chars().nth(i).map(|ch| Value::Word(ch as u32)),
        Value::Array(a) => a.get(i).copied().map(Value::Byte),
        Value::Group(_, g) => g.get(i).cloned(),
        _ => unreachable!(),
    };
    value.map_or(Value::None, |item| Value::Some(item.into()))
}

fn update(list: &mut Value, i: u32, new: Value) -> bool {
    let Value::Group(_, items) = list else {
        unreachable!()
    };
    if i as usize >= items.len() {
        return false;
    }
    Rc::make_mut(items)[i as usize] = new;
    true
}

pub fn apply(
    op: Data,
    p: &Program,
    id: usize,
    node: &Expr,
    values: &mut Vec<Value>,
    locals: &mut [Value],
    rt: &mut crate::resources::ResourceRuntime,
) -> ResultValue {
    let mut take = || values.pop().expect("checked data arguments");
    Ok(match op {
        Data::Signed(n) => Value::Signed(n),
        Data::Float(bits) => Value::Float(bits),
        Data::Text(i) => Value::Text(p.functions[id].literals[i].clone()),
        Data::List | Data::Struct(_) => {
            let name = match op {
                Data::Struct(i) => p.package.types.definitions[i].name.text.as_str(),
                _ => "list",
            };
            let items = values.split_off(values.len() - node.children.len());
            Value::Group(name.into(), items.into())
        }
        Data::Variant(i, index) => {
            let def = &p.package.types.definitions[i];
            let Shape::Enum(tags) = &def.shape else {
                unreachable!()
            };
            Value::Variant(
                def.name.text.as_str().into(),
                tags[index].text.as_str().into(),
                index,
            )
        }
        Data::Field(i) => {
            let Value::Group(_, items) = take() else {
                unreachable!()
            };
            items[i].clone()
        }
        Data::Seq => {
            let last = take();
            values.truncate(values.len() - (node.children.len() - 1));
            last
        }
        Data::Set(slot) => {
            locals[slot] = take();
            Value::Unit
        }
        Data::IoErrVariant(index) => crate::resources::io_error_value(index),
        Data::IoFailureVal => {
            let items = values.split_off(values.len() - 3);
            Value::Group("io_failure".into(), items.into())
        }
        Data::Freeze(slot) | Data::Take(slot) => std::mem::replace(&mut locals[slot], Value::Unit),
        Data::BufNew => {
            let cap = take().number();
            match rt.buf_new(cap) {
                Ok(slot) => Value::Ok(Value::ByteBuf(u64::from(slot)).into()),
                Err(err) => Value::Err(crate::resources::io_error_value(err).into()),
            }
        }
        Data::BufLen(owner) => {
            let Value::ByteBuf(slot) = locals[owner] else {
                unreachable!("checked byte_buf owner")
            };
            Value::Word(rt.buf_len(slot as u32))
        }
        Data::BufCap(owner) => {
            let Value::ByteBuf(slot) = locals[owner] else {
                unreachable!("checked byte_buf owner")
            };
            Value::Word(rt.buf_cap(slot as u32))
        }
        Data::BufAt(owner) => {
            let index = take().number();
            let Value::ByteBuf(slot) = locals[owner] else {
                unreachable!("checked byte_buf owner")
            };
            rt.buf_at(slot as u32, index)
                .map_or(Value::None, |b| Value::Some(Value::Byte(b).into()))
        }
        Data::BufPush(owner) => {
            let byte = take().number() as u8;
            let Value::ByteBuf(slot) = locals[owner] else {
                unreachable!("checked byte_buf owner")
            };
            Value::Bool(rt.buf_push(slot as u32, byte))
        }
        Data::BufSet(owner) => {
            let byte = take().number() as u8;
            let index = take().number();
            let Value::ByteBuf(slot) = locals[owner] else {
                unreachable!("checked byte_buf owner")
            };
            Value::Bool(rt.buf_set(slot as u32, index, byte))
        }
        Data::FileRead(file_slot, buf_owner) => {
            let max_bytes = take().number();
            let Value::File(fslot) = locals[file_slot] else {
                unreachable!("checked scoped file")
            };
            let Value::ByteBuf(bslot) = locals[buf_owner] else {
                unreachable!("checked byte_buf owner")
            };
            match rt.file_read(fslot as u32, bslot as u32, max_bytes) {
                Ok(n) => Value::Ok(Value::Word(n).into()),
                Err(err) => Value::Err(crate::resources::io_error_value(err).into()),
            }
        }
        Data::Cancelled => Value::Bool(rt.is_cancelled()),
        Data::Write(slot) => {
            let new = take();
            Value::Bool(update(&mut locals[slot], take().number(), new))
        }
        Data::Updated => {
            let new = take();
            let i = take().number();
            let mut v = take();
            if update(&mut v, i, new) {
                Value::Some(v.into())
            } else {
                Value::None
            }
        }
        Data::Concat => {
            let (Value::Text(b), Value::Text(a)) = (take(), take()) else {
                unreachable!()
            };
            if a.len() + b.len() > MAX_TEXT {
                return Err("trap.capacity");
            }
            Value::Text(format!("{a}{b}").into())
        }
        Data::Chars => {
            let Value::Text(s) = take() else {
                unreachable!()
            };
            Value::Word(s.chars().count() as u32)
        }
        Data::Sqrt => {
            let Value::Float(bits) = take() else {
                unreachable!()
            };
            let n = f32::from_bits(bits);
            if n < 0.0 {
                return Err("trap.domain");
            }
            Value::Float(finite(n.sqrt())?)
        }
        Data::Hypot3 => {
            let inputs = std::array::from_fn(|_| {
                let Value::Float(bits) = take() else {
                    unreachable!()
                };
                bits
            });
            Value::Float(hypot3(inputs)?)
        }
        Data::AsFloat => {
            let n = match take() {
                Value::Signed(i) => i as f32,
                other => other.number() as f32,
            };
            Value::Float(finite(n)?)
        }
        _ => unreachable!("binding and control forms have separate evaluation rules"),
    })
}
