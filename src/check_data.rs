use super::*;

type Checked = (Op, Type, Vec<Expr>);

impl Checker<'_> {
    pub(super) fn ownership(&self, r: &Raw, why: &str) -> Failure {
        issue("R001", "ownership", why).in_node(self.symbol, &r.site)
    }

    fn nominal(&mut self, r: &Raw, args: &[Raw], id: usize) -> Outcome<Checked> {
        let def = &self.package.types.definitions[id];
        let ty = Type::Named(def.name.text.as_str().into());
        match &def.shape {
            Shape::Struct(fields) => {
                let values = args
                    .iter()
                    .zip(fields)
                    .map(|(arg, (_, t))| self.expression(arg, Some(t)))
                    .collect::<Outcome<Vec<_>>>()?;
                Ok((Op::Data(Data::Struct(id)), ty, values))
            }
            Shape::Enum(tags) => {
                let index = tags
                    .iter()
                    .position(|tag| tag.text == args[0].head)
                    .ok_or_else(|| {
                        self.error(r, format!("unknown variant '{}' of {ty}", args[0].head))
                    })?;
                Ok((Op::Data(Data::Variant(id, index)), ty, Vec::new()))
            }
        }
    }

    fn select(&mut self, r: &Raw, args: &[Raw], expected: Option<&Type>) -> Outcome<Checked> {
        let selector = self.expression(&args[0], None)?;
        if selector.ty == Type::IoFailure && r.head == "field" {
            let (index, ty) = match args[1].head.as_str() {
                "primary" => (0, Type::IoError),
                "secondary" => (1, Type::Option(Type::IoError.into())),
                "omitted" => (2, Type::U32),
                other => {
                    return Err(self.error(r, format!("io_failure has no field '{other}'")));
                }
            };
            return Ok((Op::Data(Data::Field(index)), ty, vec![selector]));
        }
        if selector.ty == Type::IoError && r.head == "match" {
            let tags = data::IO_ERRORS;
            if args.len() != 1 + 2 * tags.len()
                || tags
                    .iter()
                    .zip(args[1..].chunks_exact(2))
                    .any(|(&tag, pair)| tag != pair[0].head)
            {
                let order = tags.join(", ");
                return Err(self.error(
                    r,
                    format!("match must cover every variant once in order ({order})"),
                ));
            }
            let mut children = vec![selector];
            let mut ty = expected.cloned();
            let before = self.access.clone();
            let mut joined = None;
            for pair in args[1..].chunks_exact(2) {
                self.access.clone_from(&before);
                let arm = self.expression(&pair[1], ty.as_ref())?;
                if !access_compatible(
                    joined.get_or_insert_with(|| self.access.clone()),
                    &self.access,
                ) {
                    return Err(self.ownership(
                        &pair[1],
                        "all match arms must leave owners in the same state",
                    ));
                }
                ty = Some(arm.ty.clone());
                children.push(arm);
            }
            return Ok((Op::Data(Data::Match), ty.unwrap(), children));
        }
        let Type::Named(name) = &selector.ty else {
            return Err(self.error(r, "expected a struct or enum"));
        };
        let id = self.package.types.find(name).unwrap();
        if !self.package.can_construct(self.id, id) {
            return Err(issue(
                "N001",
                "imports",
                format!("type '{name}' requires a direct import"),
            )
            .in_node(self.symbol, &r.site));
        }
        match (&self.package.types.definitions[id].shape, r.head.as_str()) {
            (Shape::Struct(fields), "field") => {
                if self.package.types.is_owned(&selector.ty) {
                    return Err(self.ownership(
                        r,
                        "cannot extract a field from an owned struct; partial moves are not supported",
                    ));
                }
                let (index, (_, t)) = fields
                    .iter()
                    .enumerate()
                    .find(|(_, (label, _))| label.text == args[1].head)
                    .ok_or_else(|| {
                        self.error(r, format!("{name} has no field '{}'", args[1].head))
                    })?;
                Ok((Op::Data(Data::Field(index)), t.clone(), vec![selector]))
            }
            (Shape::Enum(tags), "match") => {
                if args.len() != 1 + 2 * tags.len()
                    || tags
                        .iter()
                        .zip(args[1..].chunks_exact(2))
                        .any(|(tag, pair)| tag.text != pair[0].head)
                {
                    let order = tags
                        .iter()
                        .map(|tag| tag.text.as_str())
                        .collect::<Vec<_>>()
                        .join(", ");
                    return Err(self.error(
                        r,
                        format!("match must cover every variant once in order ({order})"),
                    ));
                }
                let mut children = vec![selector];
                let mut ty = expected.cloned();
                let before = self.access.clone();
                let mut joined = None;
                for pair in args[1..].chunks_exact(2) {
                    self.access.clone_from(&before);
                    let arm = self.expression(&pair[1], ty.as_ref())?;
                    if !access_compatible(
                        joined.get_or_insert_with(|| self.access.clone()),
                        &self.access,
                    ) {
                        return Err(self.ownership(
                            &pair[1],
                            "all match arms must leave owners in the same state",
                        ));
                    }
                    ty = Some(arm.ty.clone());
                    children.push(arm);
                }
                Ok((Op::Data(Data::Match), ty.unwrap(), children))
            }
            _ => Err(self.error(r, "field reads a struct and match selects an enum")),
        }
    }

    fn mutation(&mut self, r: &Raw, args: &[Raw], expected: Option<&Type>) -> Outcome<Checked> {
        let name = r.head.as_str();
        if matches!(name, "var" | "own") {
            let init = self.expression(&args[1], None)?;
            if name == "var" && self.package.types.is_owned(&init.ty) {
                return Err(self.ownership(
                    r,
                    "var requires a copyable type; owned values cannot be overwritten",
                ));
            }
            if name == "own" && !matches!(init.ty, Type::List(_, _)) {
                return Err(self.ownership(r, "own requires a fixed list"));
            }
            let slot = self.bind(&args[0], init.ty.clone());
            let op = if name == "own" {
                self.access[slot] = Access::Owner;
                Data::Own(slot)
            } else {
                self.access[slot] = Access::Variable;
                Data::Var(slot)
            };
            let body = self.expression(&args[2], expected)?;
            self.access[slot] = Access::Value;
            return Ok((Op::Data(op), body.ty.clone(), vec![init, body]));
        }
        let slot = self.slots[&args[0].head];
        let ty = self.bindings[slot].clone().expect("resolved variable");
        let access = self.access[slot];
        if name == "set" {
            if access != Access::Variable {
                return Err(self.ownership(r, "set requires a local var"));
            }
            let v = self.expression(&args[1], Some(&ty))?;
            return Ok((Op::Data(Data::Set(slot)), Type::Unit, vec![v]));
        }
        if name == "write" {
            let (Access::View(owner, true), Type::List(elem, _)) = (access, ty) else {
                return Err(self.ownership(r, "write requires a live edit loan"));
            };
            let i = self.expression(&args[1], Some(&Type::U32))?;
            let v = self.expression(&args[2], Some(&elem))?;
            return Ok((Op::Data(Data::Write(owner)), Type::Bool, vec![i, v]));
        }
        if matches!(
            name,
            "buf_len" | "buf_cap" | "buf_at" | "buf_push" | "buf_set"
        ) {
            let writable = matches!(name, "buf_push" | "buf_set");
            let Access::View(owner, is_mut) = access else {
                return Err(self.ownership(
                    r,
                    if writable {
                        "buffer mutation requires a live edit loan of byte_buf"
                    } else {
                        "buffer read requires a live borrow or edit loan of byte_buf"
                    },
                ));
            };
            if self.bindings[owner] != Some(Type::ByteBuf) {
                return Err(self.ownership(r, "buffer operations require a loan of byte_buf"));
            }
            if writable && !is_mut {
                return Err(self.ownership(r, "buffer mutation requires a live edit loan"));
            }
            return Ok(match name {
                "buf_len" => (Op::Data(Data::BufLen(owner)), Type::U32, vec![]),
                "buf_cap" => (Op::Data(Data::BufCap(owner)), Type::U32, vec![]),
                "buf_at" => {
                    let i = self.expression(&args[1], Some(&Type::U32))?;
                    (
                        Op::Data(Data::BufAt(owner)),
                        Type::Option(Type::U8.into()),
                        vec![i],
                    )
                }
                "buf_push" => {
                    let b = self.expression(&args[1], Some(&Type::U8))?;
                    (Op::Data(Data::BufPush(owner)), Type::Bool, vec![b])
                }
                "buf_set" => {
                    let i = self.expression(&args[1], Some(&Type::U32))?;
                    let b = self.expression(&args[2], Some(&Type::U8))?;
                    (Op::Data(Data::BufSet(owner)), Type::Bool, vec![i, b])
                }
                _ => unreachable!(),
            });
        }
        if name == "borrow" {
            if !matches!(ty, Type::List(_, _) | Type::ByteBuf) {
                return Err(self.ownership(r, "borrow requires an owned fixed list or byte_buf"));
            }
            let next_lock = match access {
                Access::Owner => Access::Locked {
                    readers: 1,
                    writer: false,
                },
                Access::Locked {
                    readers,
                    writer: false,
                } => Access::Locked {
                    readers: readers + 1,
                    writer: false,
                },
                Access::Moved(at) => return Err(self.moved_error(r, at)),
                Access::Locked { writer: true, .. } => {
                    return Err(self.ownership(r, "owner is already on loan"));
                }
                _ => return Err(self.ownership(r, "expected a live owner")),
            };
            let local = self.bind(&args[1], ty);
            self.access[slot] = next_lock;
            self.access[local] = Access::View(slot, false);
            let body = self.expression(&args[2], expected)?;
            self.access[local] = Access::Value;
            self.access[slot] = access;
            return Ok((
                Op::Data(Data::Loan(slot, local, false)),
                body.ty.clone(),
                vec![body],
            ));
        }
        match access {
            Access::Owner => (),
            Access::Moved(at) => return Err(self.moved_error(r, at)),
            Access::Locked { .. } => return Err(self.ownership(r, "owner is already on loan")),
            _ => return Err(self.ownership(r, "expected a live owner")),
        }
        if name == "freeze" {
            if !matches!(ty, Type::List(_, _)) {
                return Err(self.ownership(
                    r,
                    "freeze requires an owned fixed list; use move_out for owned buffers",
                ));
            }
            self.access[slot] = Access::Moved(r.site.source);
            return Ok((Op::Data(Data::Freeze(slot)), ty, vec![]));
        }
        if name == "move_out" {
            if !self.package.types.is_owned(&ty) {
                return Err(self.ownership(
                    r,
                    "move_out requires an owned value such as byte_buf; use freeze for owned fixed lists",
                ));
            }
            self.access[slot] = Access::Moved(r.site.source);
            return Ok((Op::Data(Data::Take(slot)), ty, vec![]));
        }
        let owned = self.package.types.is_owned(&ty);
        let local = self.bind(&args[1], ty);
        if name == "move" {
            self.access[slot] = Access::Moved(r.site.source);
            self.access[local] = Access::Owner;
            let body = self.expression(&args[2], expected)?;
            let release = owned && self.access[local] == Access::Owner;
            self.access[local] = Access::Value;
            Ok((
                Op::Data(Data::Move(slot, local, release)),
                body.ty.clone(),
                vec![body],
            ))
        } else {
            if !matches!(self.bindings[local], Some(Type::List(_, _) | Type::ByteBuf)) {
                return Err(self.ownership(r, "edit requires an owned fixed list or byte_buf"));
            }
            self.access[slot] = Access::Locked {
                readers: 0,
                writer: true,
            };
            self.access[local] = Access::View(slot, true);
            let body = self.expression(&args[2], expected)?;
            self.access[local] = Access::Value;
            self.access[slot] = Access::Owner;
            Ok((
                Op::Data(Data::Loan(slot, local, true)),
                body.ty.clone(),
                vec![body],
            ))
        }
    }

    pub(super) fn data(
        &mut self,
        r: &Raw,
        args: &[Raw],
        expected: Option<&Type>,
    ) -> Outcome<Checked> {
        let name = self.package.bound(self.id, &r.head);
        if let Some(id) = self.package.types.find(name) {
            return self.nominal(r, args, id);
        }
        let (op, ty, children) = match name {
            "i32" => (
                Data::Signed(data::signed(&args[0].head).unwrap()),
                Type::I32,
                vec![],
            ),
            _ if name.starts_with('"') => {
                let text = data::text_literal(name)
                    .ok_or_else(|| self.error(r, "text literal exceeds 255 UTF-8 bytes"))?;
                self.literals.push(text);
                (Data::Text(self.literals.len() - 1), Type::Text, vec![])
            }
            _ if r.literal() => {
                let bits = data::float(name).ok_or_else(|| {
                    self.error(r, "use i32(-1) for a negative integer or -1.0 for f32")
                })?;
                (Data::Float(bits), Type::F32, vec![])
            }
            "struct" | "enum" | "module" | "use" | "f32" | "text" | "byte_buf" | "file" => {
                return Err(self.error(r, "expected an expression"));
            }
            "io_error" => {
                let index = data::IO_ERRORS
                    .iter()
                    .position(|&tag| tag == args[0].head)
                    .ok_or_else(|| {
                        self.error(r, format!("unknown variant '{}' of io_error", args[0].head))
                    })?;
                (Data::IoErrVariant(index), Type::IoError, vec![])
            }
            "io_failure" => (
                Data::IoFailureVal,
                Type::IoFailure,
                vec![
                    self.expression(&args[0], Some(&Type::IoError))?,
                    self.expression(&args[1], Some(&Type::Option(Type::IoError.into())))?,
                    self.expression(&args[2], Some(&Type::U32))?,
                ],
            ),
            "buf_new" => {
                self.require_effects(
                    r,
                    Effects {
                        alloc: true,
                        ..Effects::default()
                    },
                    "buf_new",
                )?;
                let cap = self.expression(&args[0], Some(&Type::U32))?;
                (
                    Data::BufNew,
                    Type::Result(Type::ByteBuf.into(), Type::IoError.into()),
                    vec![cap],
                )
            }
            "cancelled" => {
                self.require_effects(
                    r,
                    Effects {
                        cancel: true,
                        ..Effects::default()
                    },
                    "cancelled",
                )?;
                (Data::Cancelled, Type::Bool, vec![])
            }
            "using_file" => return self.check_using_file(r, args, expected),
            "file_read" => {
                self.require_effects(
                    r,
                    Effects {
                        io: true,
                        ..Effects::default()
                    },
                    "file_read",
                )?;
                let file_slot = self.slots[&args[0].head];
                if self.access[file_slot] != Access::Scoped {
                    return Err(self.ownership(
                        r,
                        "file_read requires a live scoped file handle from using_file",
                    ));
                }
                let view_slot = self.slots[&args[1].head];
                let Access::View(owner, true) = self.access[view_slot] else {
                    return Err(
                        self.ownership(r, "file_read requires a live edit loan of byte_buf")
                    );
                };
                if self.bindings[owner] != Some(Type::ByteBuf) {
                    return Err(
                        self.ownership(r, "file_read destination must be an edit loan of byte_buf")
                    );
                }
                let max_bytes = self.expression(&args[2], Some(&Type::U32))?;
                (
                    Data::FileRead(file_slot, owner),
                    Type::Result(Type::U32.into(), Type::IoError.into()),
                    vec![max_bytes],
                )
            }
            "field" | "match" => return self.select(r, args, expected),
            "var" | "set" | "own" | "move" | "borrow" | "edit" | "freeze" | "write"
            | "move_out" | "buf_len" | "buf_cap" | "buf_at" | "buf_push" | "buf_set" => {
                return self.mutation(r, args, expected);
            }
            "seq" => {
                let mut children = Vec::new();
                for arg in &args[..args.len() - 1] {
                    children.push(self.expression(arg, Some(&Type::Unit))?);
                }
                let last = self.expression(args.last().unwrap(), expected)?;
                let ty = last.ty.clone();
                children.push(last);
                (Data::Seq, ty, children)
            }
            "list" => {
                let hint = if let Some(Type::List(t, _)) = expected {
                    Some(t.as_ref())
                } else {
                    None
                };
                let first = self.expression(&args[0], hint)?;
                let elem = first.ty.clone();
                let mut children = vec![first];
                for arg in &args[1..] {
                    children.push(self.expression(arg, Some(&elem))?);
                }
                (
                    Data::List,
                    Type::List(elem.into(), args.len() as u16),
                    children,
                )
            }
            "updated" => {
                let list = self.expression(&args[0], None)?;
                let Type::List(elem, _) = &list.ty else {
                    return Err(self.error(r, "updated requires a fixed list"));
                };
                let index = self.expression(&args[1], Some(&Type::U32))?;
                let value = self.expression(&args[2], Some(elem))?;
                (
                    Data::Updated,
                    Type::Option(list.ty.clone().into()),
                    vec![list, index, value],
                )
            }
            "chars" => (
                Data::Chars,
                Type::U32,
                vec![self.expression(&args[0], Some(&Type::Text))?],
            ),
            "concat" => (
                Data::Concat,
                Type::Text,
                vec![
                    self.expression(&args[0], Some(&Type::Text))?,
                    self.expression(&args[1], Some(&Type::Text))?,
                ],
            ),
            "sqrt" => (
                Data::Sqrt,
                Type::F32,
                vec![self.expression(&args[0], Some(&Type::F32))?],
            ),
            data::HYPOT3 => (
                Data::Hypot3,
                Type::F32,
                args.iter()
                    .map(|arg| self.expression(arg, Some(&Type::F32)))
                    .collect::<Outcome<_>>()?,
            ),
            "to_f32" => {
                let arg = self.expression(&args[0], None)?;
                if !matches!(arg.ty, Type::I32 | Type::U8 | Type::U32) {
                    return Err(self.error(r, "to_f32 requires an integer"));
                }
                (Data::AsFloat, Type::F32, vec![arg])
            }
            _ => return Err(self.error(r, format!("unsupported operation '{name}'"))),
        };
        Ok((Op::Data(op), ty, children))
    }

    #[inline(never)]
    fn check_using_file(
        &mut self,
        r: &Raw,
        args: &[Raw],
        expected: Option<&Type>,
    ) -> Outcome<Checked> {
        self.require_effects(
            r,
            Effects {
                io: true,
                ..Effects::default()
            },
            "using_file",
        )?;
        let cap_slot = self.expression(&args[0], Some(&Type::U32))?;
        let file_slot = self.bind(&args[1], Type::File);
        self.access[file_slot] = Access::Scoped;
        let body = match expected {
            Some(Type::Result(ok_t, err_t)) if **err_t == Type::IoFailure => {
                let prefer_failure = self.tail_returns_io_failure(&args[2]);
                let primary = Type::Result(
                    ok_t.clone(),
                    if prefer_failure {
                        Type::IoFailure
                    } else {
                        Type::IoError
                    }
                    .into(),
                );
                let alternate = Type::Result(
                    ok_t.clone(),
                    if prefer_failure {
                        Type::IoError
                    } else {
                        Type::IoFailure
                    }
                    .into(),
                );
                let snap_access = self.access.clone();
                let snap_bindings = self.bindings.clone();
                let snap_lits = self.literals.len();
                match self.expression(&args[2], Some(&primary)) {
                    Ok(expr) => expr,
                    Err(first_err) if first_err.code == "T001" && self.using_retries > 0 => {
                        self.using_retries -= 1;
                        self.access = snap_access;
                        self.bindings = snap_bindings;
                        self.literals.truncate(snap_lits);
                        match self.expression(&args[2], Some(&alternate)) {
                            Ok(expr) => expr,
                            Err(_) => return Err(first_err),
                        }
                    }
                    Err(other) => return Err(other),
                }
            }
            _ => self.expression(&args[2], None)?,
        };
        self.access[file_slot] = Access::Value;
        let Type::Result(ok_t, err_t) = &body.ty else {
            return Err(self.error(
                &args[2],
                "using_file body must return result(T,io_error) or result(T,io_failure)",
            ));
        };
        let body_is_failure = match err_t.as_ref() {
            Type::IoError => false,
            Type::IoFailure => true,
            _ => {
                return Err(self.error(
                    &args[2],
                    "using_file body error type must be io_error or io_failure",
                ));
            }
        };
        Ok((
            Op::Data(Data::UsingFile(file_slot, body_is_failure)),
            Type::Result(ok_t.clone(), Type::IoFailure.into()),
            vec![cap_slot, body],
        ))
    }

    fn tail_returns_io_failure(&self, r: &Raw) -> bool {
        let args = r.args.as_deref().unwrap_or(&[]);
        match r.head.as_str() {
            "using_file" => true,
            "err" => args.first().is_some_and(|a| a.head == "io_failure"),
            "let" | "var" | "own" | "move" | "borrow" | "edit" => {
                args.get(2).is_some_and(|b| self.tail_returns_io_failure(b))
            }
            "seq" => args.last().is_some_and(|b| self.tail_returns_io_failure(b)),
            "if" => {
                args.get(1).is_some_and(|b| self.tail_returns_io_failure(b))
                    || args.get(2).is_some_and(|b| self.tail_returns_io_failure(b))
            }
            "opt" => {
                args.get(1).is_some_and(|b| self.tail_returns_io_failure(b))
                    || args.get(3).is_some_and(|b| self.tail_returns_io_failure(b))
            }
            "res" => {
                args.get(2).is_some_and(|b| self.tail_returns_io_failure(b))
                    || args.get(4).is_some_and(|b| self.tail_returns_io_failure(b))
            }
            "match" => args
                .iter()
                .skip(2)
                .step_by(2)
                .any(|b| self.tail_returns_io_failure(b)),
            _ => {
                let bound = self.package.bound(self.id, &r.head);
                self.functions.get(bound).is_some_and(|&fid| {
                    matches!(
                        &self.module.declarations[fid].0.result,
                        Type::Result(_, err) if **err == Type::IoFailure
                    )
                })
            }
        }
    }
}
