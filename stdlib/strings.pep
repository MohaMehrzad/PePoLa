module strings
fn is_empty(s:text)->bool!{}=eq(len(s),0)
fn is_ascii(s:text)->bool!{}=eq(len(s),chars(s))
fn try_concat(a:text,b:text)->option(text)!{}=if(lt(255,add(len(a),len(b))),none,some(concat(a,b)))
