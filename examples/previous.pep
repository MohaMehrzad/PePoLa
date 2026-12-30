fn previous(n:u32)->option(u32)!{}=if(eq(n,0),none,some(sub(n,1)))
