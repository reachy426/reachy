static half4 water(float2 p, SwiftUI::Layer layer, float2 center, float s, float t) {
    float2 origin = center + s * float2(0.13 * sin(phase(t, 8.0)), 0.075 * cos(phase(t, 6.0)));
    float2 d = p - origin;
    float r = length(d);
    float2 outward = d / max(1.0, r);
    float lead = fract(t / 4.0 + 0.24);
    float echo = fract(lead + 0.47);
    float front = r - lead * s * 0.77;
    float back = r - echo * s * 0.77;
    float band = max(10.0, s * 0.068);
    float crest = exp2(-pow(front / band, 2.0)) * sin(lead * 3.1415927);
    float following = exp2(-pow(back / band, 2.0)) * sin(echo * 3.1415927);
    float displacement = 10.5 * sin(front * 0.184) * crest + 5.6 * sin(back * 0.199) * following;
    half4 ink = layer.sample(p + outward * displacement);
    return litTint(ink, half3(0.49h, 0.86h, 0.97h), half(0.19 * crest + 0.09 * following));
}

static half4 jelly(float2 p, SwiftUI::Layer layer, float2 center, float s, float t, float hit) {
    float2 uv = (p - center) / max(28.0, s * 0.39);
    float local = exp2(-dot(uv, uv) * 0.86);
    float2 idle = float2(sin(phase(t, 6.0) + uv.y * 2.2), cos(phase(t, 5.0) + uv.x * 2.0));
    float2 bend = float2(-uv.x * 23.0 + uv.y * 6.7, uv.y * 29.0 + sin(uv.x * 2.7) * 5.8);
    float2 offset = local * (2.65 * idle + hit * bend);
    half4 ink = layer.sample(p + clamp(offset, -30.0, 30.0));
    float sheen = local * abs(hit) * (0.54 + 0.46 * sin(uv.x * 3.8 + uv.y * 2.5));
    return litTint(ink, half3(0.89h, 0.72h, 1.0h), half(0.19 * sheen));
}

static half4 frost(float2 p, SwiftUI::Layer layer, float2 center, float s, float t) {
    float2 lens = center + s * float2(0.34 * sin(phase(t, 8.0)), 0.054 * cos(phase(t, 6.0)));
    float2 d = spin(p - lens, -0.31) / s;
    float pane = (1.0 - smoothstep(0.07, 0.30, abs(d.x))) * (1.0 - smoothstep(0.19, 0.57, abs(d.y)));
    half4 clear = layer.sample(p);
    if (pane < 0.001) return clear;
    float scatter = 3.5 + 6.2 * pane;
    half4 cloud = clear * 0.20h;
    cloud += layer.sample(p + float2(scatter, 0)) * 0.17h;
    cloud += layer.sample(p - float2(scatter, 0)) * 0.17h;
    cloud += layer.sample(p + float2(0.28, 0.91) * scatter) * 0.16h;
    cloud += layer.sample(p - float2(0.58, 0.77) * scatter) * 0.16h;
    cloud += layer.sample(p + float2(-0.87, 0.43) * scatter) * 0.14h;
    half4 ink = mix(clear, cloud, half(0.91 * pane));
    float grain = fract(sin(dot(floor(p * 2.0), float2(12.9898, 78.233))) * 43758.545);
    return litTint(ink, half3(0.69h, 0.84h, 0.95h), half(pane * (0.18 + grain * 0.06)));
}

static half4 iridescent(float2 p, SwiftUI::Layer layer, float2 center, float s, float t) {
    half4 ink = layer.sample(p);
    float2 d = (p - center) / s;
    float thickness = 13.0 * d.x + 7.0 * d.y + 2.0 * sin(d.y * 8.0 - phase(t, 8.0)) + phase(t, 6.0);
    half3 bands = half3(0.52 + 0.42 * cos(thickness + float3(0.4, -1.7, 2.3)));
    float wave = 0.45 + 0.28 * sin(d.x * 7.0 + d.y * 4.0 + phase(t, 8.0) + 0.8 * cos(phase(t, 12.0)));
    return litTint(ink, bands, half(wave));
}
