module buffer
fn replace(i:u32,n:u32)->list(u32,3)!{}=own(buf,list(1,2,3),let(changed,edit(buf,v,write(v,i,n)),move(buf,next,freeze(next))))
fn main(i:u32,n:u32)->u32!{}=let(xs,replace(i,n),fold(len(xs),j,total,0,opt(at(xs,j),total,item,add(total,item))))
fn test_written()->bool!{}=eq(main(1,38),42)
fn test_missed()->bool!{}=eq(main(3,38),6)
fn test_copy()->bool!{}=let(xs,list(1,2),opt(updated(xs,1,9),false,ys,if(eq(xs,list(1,2)),eq(ys,list(1,9)),false)))
fn test_view()->bool!{}=own(buf,list(42),borrow(buf,view,opt(at(view,0),false,n,eq(n,42))))
