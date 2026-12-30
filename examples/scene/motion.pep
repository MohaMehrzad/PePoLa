module motion
use geometry
struct body(position:vec3,velocity:vec3)
enum mode(paused,running,stopped)
fn advance(b:body,dt:f32,state:mode)->body!{}=match(state,paused,b,running,body(translate(field(b,position),scale(field(b,velocity),dt)),field(b,velocity)),stopped,body(field(b,position),vec3(0.0,0.0,0.0)))
