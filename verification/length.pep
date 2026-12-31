module measure
use geometry
fn main(z:f32)->f32!{}=length(vec3(12000003.0,16000004.0,z))
fn test_tie()->bool!{}=eq(main(0.0),20000004.0)
fn test_above()->bool!{}=eq(main(1.0e-45),20000006.0)
fn test_large()->bool!{}=eq(length(vec3(2.72225918e38,2.04169367e38,0.0)),3.4028235e38)
