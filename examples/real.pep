module real
fn main(x:f32)->f32!{}=x
fn test_fraction()->bool!{}=eq(mul(0.5,0.25),0.125)
fn test_small()->bool!{}=lt(0.0,1.0e-45)
fn test_zero()->bool!{}=eq(-0.0,0.0)
