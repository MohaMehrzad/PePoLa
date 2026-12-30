module math
fn abs_f32(x:f32)->f32!{}=if(lt(x,0.0),sub(0.0,x),x)
fn clamp_f32(x:f32,low:f32,high:f32)->f32!{}=if(lt(x,low),low,if(lt(high,x),high,x))
fn lerp(a:f32,b:f32,t:f32)->f32!{}=if(eq(t,0.0),a,if(eq(t,1.0),b,let(y,if(eq(lt(a,0.0),lt(b,0.0)),if(lt(t,0.5),add(a,mul(sub(b,a),t)),add(b,mul(sub(a,b),sub(1.0,t)))),add(mul(sub(1.0,t),a),mul(t,b))),if(lt(t,0.0),y,if(lt(1.0,t),y,if(lt(a,b),clamp_f32(y,a,b),clamp_f32(y,b,a)))))))
fn min_u32(a:u32,b:u32)->u32!{}=if(lt(a,b),a,b)
fn max_u32(a:u32,b:u32)->u32!{}=if(lt(a,b),b,a)
