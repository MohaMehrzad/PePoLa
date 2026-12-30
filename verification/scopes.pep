module scopes
struct snapshot(first:list(u32,2),last:list(u32,2),label:text)
fn put(xs:list(u32,2),i:u32,n:u32)->list(u32,2)!{}=own(buf,xs,let(did,edit(buf,v,write(v,i,n)),move(buf,next,freeze(next))))
fn kind(initial:bool)->result(list(u32,2),text)!{}=if(initial,ok(list(5,6)),err("edit"))
fn main(n:u32,i:u32)->snapshot!{}=var(cur,list(1,2),seq(let(one,"first",unit),let(two,"second",unit),snapshot(cur,fold(n,j,a,cur,seq(set(cur,put(a,i,add(40,j))),cur)),res(kind(eq(n,0)),xs,opt(at(xs,0),"empty",v,if(eq(v,5),"seed","other")),why,concat(why,"ed")))))
fn test_seed()->bool!{}=eq(main(0,0),snapshot(list(1,2),list(1,2),"seed"))
fn test_repeated()->bool!{}=eq(main(3,1),snapshot(list(1,2),list(1,42),"edited"))
fn test_outside()->bool!{}=eq(main(7,2),snapshot(list(1,2),list(1,2),"edited"))
