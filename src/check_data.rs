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
                    if joined.get_or_insert_with(|| self.access.clone()) != &self.access {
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
        match access {
            Access::Owner => (),
            Access::Moved => return Err(self.ownership(r, "use after move or freeze")),
            Access::Locked => return Err(self.ownership(r, "owner is already on loan")),
            _ => return Err(self.ownership(r, "expected a live owner")),
        }
        if name == "freeze" {
            self.access[slot] = Access::Moved;
            return Ok((Op::Data(Data::Freeze(slot)), ty, vec![]));
        }
        let local = self.bind(&args[1], ty);
        let op = if name == "move" {
            self.access[slot] = Access::Moved;
            self.access[local] = Access::Owner;
            Data::Move(slot, local)
        } else {
            self.access[slot] = Access::Locked;
            self.access[local] = Access::View(slot, name == "edit");
            Data::Loan(slot, local, name == "edit")
        };
        let body = self.expression(&args[2], expected)?;
        self.access[local] = Access::Value;
        if name != "move" {
            self.access[slot] = Access::Owner;
        }
        Ok((Op::Data(op), body.ty.clone(), vec![body]))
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
            "struct" | "enum" | "module" | "use" | "f32" | "text" => {
                return Err(self.error(r, "expected an expression"));
            }
            "field" | "match" => return self.select(r, args, expected),
            "var" | "set" | "own" | "move" | "borrow" | "edit" | "freeze" | "write" => {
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
}
