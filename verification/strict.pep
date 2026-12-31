module strict
fn main(a:u32,b:u32)->bool!{}=lt(b,a)
fn test_lower()->bool!{}=eq(main(2,8),false)
fn test_higher()->bool!{}=eq(main(8,2),true)
fn test_equal()->bool!{}=eq(main(5,5),false)
