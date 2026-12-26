#version 440
// how: x = planes (1 RGB, 2 or 3 YUV), y = transfer (0 as it is, 1 PQ, 2 HLG), z = scale of the samples, w = 1 when light, effect or screen is set
// look: x = grey (1 the eye's, 2 only green), y = what is laid over (1 mixed, 2 screened, 3 away from the blurred, 4 away from the grey), z = how much, w = strength
// more: x = dark in the corners, y = grain. zw: where the grain begins. soft: x = level of the small copy, yz = step, w = unused
layout(location = 0) in vec2 at;
layout(location = 1) in vec2 whole;
layout(location = 0) out vec4 result;
layout(std140, binding = 0) uniform Film { mat4 place; mat4 colour; mat4 gamut; vec4 area; vec4 how; vec4 look; vec4 more; vec4 soft; vec4 grains; };
layout(binding = 1) uniform sampler2D first;
layout(binding = 2) uniform sampler2D second;
layout(binding = 3) uniform sampler2D third;
layout(binding = 4) uniform sampler2D curves;       // a row for the light, one for the effect and one for the screen
layout(binding = 5) uniform sampler2D noise;

// Light in the scene, where 1.0 is ordinary white (203 nits)
vec3 pq(vec3 v) {
    vec3 p = pow(max(v, 0.0), vec3(1.0 / 78.84375));
    return pow(max(p - 0.8359375, 0.0) / (18.8515625 - 18.6875 * p), vec3(1.0 / 0.1593017578125)) * 10000.0 / 203.0;
}
vec3 hlg(vec3 v) {
    vec3 low = v * v / 3.0, high = (exp((v - 0.55991073) / 0.17883277) + 0.28466892) / 12.0;
    vec3 scene = mix(low, high, step(vec3(0.5), v));
    return scene * pow(max(dot(scene, vec3(0.2627, 0.678, 0.0593)), 1e-6), 0.2) * 1000.0 / 203.0;
}
vec3 samples(vec2 p, float level) {
    if (how.x < 1.5) return textureLod(first, p, level).rgb;
    float small = max(level - 1.0, 0.0);            // the colours have half the size already
    vec2 uv = how.x < 2.5 ? textureLod(second, p, small).rg : vec2(textureLod(second, p, small).r, textureLod(third, p, small).r);
    return vec3(textureLod(first, p, level).r, uv);
}
vec3 curved(vec3 c, float row) {
    vec3 x = (clamp(c, 0.0, 1.0) * 255.0 + 0.5) / 256.0;
    float y = (row + 0.5) / 3.0;
    return vec3(textureLod(curves, vec2(x.r, y), 0.0).r, textureLod(curves, vec2(x.g, y), 0.0).g, textureLod(curves, vec2(x.b, y), 0.0).b);
}
vec3 shown(vec3 c) {
    if (how.x > 1.5) c = (colour * vec4(c * how.z, 1.0)).rgb;
    if (how.y > 0.5) {
        c = how.y < 1.5 ? pq(c) : hlg(c);
        c = max((gamut * vec4(c, 0.0)).rgb, 0.0);
        float top = max(max(c.r, c.g), max(c.b, 1e-6));     // the brightest is bent down, and the hue stays
        c *= (1.0 + top / 24.0) / (1.0 + top * 0.45);
        c = mix(c * 12.92, 1.055 * pow(max(c, 1e-6), vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), c));
    }
    c = clamp(c, 0.0, 1.0);
    return how.w > 0.5 ? curved(c, 0.0) : c;
}
vec3 grey(vec3 c) { return vec3(dot(c, vec3(11.0, 16.0, 5.0) / 32.0)); }
vec3 tinted(vec3 c) { return curved(look.x < 0.5 ? c : look.x < 1.5 ? grey(c) : c.ggg, 1.0); }
vec3 blurred() {
    vec3 sum = vec3(0.0);
    for (int x = -1; x <= 1; x++) for (int y = -1; y <= 1; y++)
        sum += samples(at + vec2(x, y) * soft.yz, soft.x) * float((2 - abs(x)) * (2 - abs(y))) / 16.0;
    return shown(sum);
}
vec3 lit(vec3 c, vec3 light) { return mix(2.0 * c * light, 1.0 - 2.0 * (1.0 - c) * (1.0 - light), step(vec3(0.5), light)); }

void main() {
    vec3 c = shown(samples(at, 0.0));
    if (look.w > 0.0) {
        vec3 before = c;
        c = tinted(c);
        if (look.y > 3.5) c = lit(c, mix(c, 1.0 - grey(c), 0.5));
        else if (look.y > 0.5) {
            vec3 b = tinted(blurred());
            c = look.y < 1.5 ? mix(c, b, look.z) : look.y < 2.5 ? mix(c, 1.0 - (1.0 - c) * (1.0 - b), look.z) : lit(c, mix(c, 1.0 - b, 0.5));
        }
        c *= 1.0 - more.x * clamp((length((whole - 0.5) / 0.72) - 0.45) / 0.55, 0.0, 1.0);
        if (more.y > 0.0) {
            float n = textureLod(noise, whole * grains.xy + more.zw, 0.0).r;
            c = mix(c, lit(vec3(n), c), more.y);
        }
        c = mix(before, c, look.w);
    }
    if (how.w > 0.5) c = curved(c, 2.0);
    result = vec4(c, 1.0);
}
