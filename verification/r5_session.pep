module r5_session
struct decision(reuse:bool,run:bool,spent:u32,complete:bool)
fn main(cost:u32,allowance:u32,unchanged:bool,cached:bool,io:bool,custom:bool,stopped:bool)->decision!{}=let(fits,if(lt(allowance,cost),false,true),let(hit,if(unchanged,if(cached,if(io,false,if(custom,false,if(stopped,false,fits))),false),false),decision(hit,if(hit,false,true),if(stopped,0,if(fits,cost,allowance)),if(stopped,false,fits))))
fn choose(a:u32,b:u32,same:bool)->u32!{}=if(same,if(lt(a,b),1,if(lt(b,a),2,0)),0)
fn divide(d:u32)->u32!{}=div(16,d)
