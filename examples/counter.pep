module counter
fn main(start:i32,delta:i32)->i32!{}=var(n,start,seq(set(n,add(n,delta)),set(n,add(n,i32(1))),n))
fn test_steps()->bool!{}=eq(main(i32(42),i32(-1)),i32(42))
fn test_negative()->bool!{}=eq(main(i32(-3),i32(1)),i32(-1))
