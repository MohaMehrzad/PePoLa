module geometry
struct vec3(x:f32,y:f32,z:f32)
fn dot(a:vec3,b:vec3)->f32!{}=add(add(mul(field(a,x),field(b,x)),mul(field(a,y),field(b,y))),mul(field(a,z),field(b,z)))
fn length(v:vec3)->f32!{}=let(ax,if(lt(field(v,x),0.0),sub(0.0,field(v,x)),field(v,x)),let(ay,if(lt(field(v,y),0.0),sub(0.0,field(v,y)),field(v,y)),let(az,if(lt(field(v,z),0.0),sub(0.0,field(v,z)),field(v,z)),let(xy,if(lt(ax,ay),ay,ax),let(m,if(lt(xy,az),az,xy),if(eq(m,0.0),0.0,let(w,vec3(div(field(v,x),m),div(field(v,y),m),div(field(v,z),m)),let(n,sqrt(dot(w,w)),mul(m,n)))))))))
fn scale(v:vec3,s:f32)->vec3!{}=vec3(mul(field(v,x),s),mul(field(v,y),s),mul(field(v,z),s))
fn translate(a:vec3,b:vec3)->vec3!{}=vec3(add(field(a,x),field(b,x)),add(field(a,y),field(b,y)),add(field(a,z),field(b,z)))
fn normalize(v:vec3)->option(vec3)!{}=let(ax,if(lt(field(v,x),0.0),sub(0.0,field(v,x)),field(v,x)),let(ay,if(lt(field(v,y),0.0),sub(0.0,field(v,y)),field(v,y)),let(az,if(lt(field(v,z),0.0),sub(0.0,field(v,z)),field(v,z)),let(xy,if(lt(ax,ay),ay,ax),let(m,if(lt(xy,az),az,xy),if(eq(m,0.0),none,let(w,vec3(div(field(v,x),m),div(field(v,y),m),div(field(v,z),m)),let(n,sqrt(dot(w,w)),some(vec3(div(field(w,x),n),div(field(w,y),n),div(field(w,z),n)))))))))))
