#version 440
// One picture of the film as a rectangle. `place` puts it on the screen: fitted, zoomed, turned and mirrored.
layout(location = 0) out vec2 at;
layout(location = 1) out vec2 whole;
layout(std140, binding = 0) uniform Film { mat4 place; mat4 colour; mat4 gamut; vec4 area; vec4 how; vec4 look; vec4 more; vec4 soft; vec4 grains; };
void main() {
    whole = vec2(gl_VertexIndex & 1, gl_VertexIndex >> 1);
    at = area.xy + whole * area.zw;
    gl_Position = place * vec4(whole, 0.0, 1.0);
}
