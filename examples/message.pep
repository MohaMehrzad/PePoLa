module message
use strings
struct greeting(line:text,bytes:u32,scalars:u32)
fn main(name:text)->greeting!{}=let(line,concat("Hi, ",name),greeting(line,len(line),chars(line)))
fn test_unicode()->bool!{}=eq(main("世界"),greeting("Hi, 世界",10,6))
fn test_emoji()->bool!{}=opt(at("🌍",0),false,cp,eq(cp,127757))
fn test_escapes()->bool!{}=eq(len("\"\\\n\r\t"),5)
fn test_ascii()->bool!{}=is_ascii("PePoLa")
