static half4 loupe(float2 p, SwiftUI::Layer layer, float2 center, float s, float t) {
    float2 lens = center + s * float2(0.24 * sin(phase(t, 6.0)), 0.065 * cos(phase(t, 8.0)));
    float r = clamp(s * 0.31, 19.0, 88.0);
    float2 d = p - lens;
    float u = length(d) / r;
    if (u >= 1.0) return layer.sample(p);
    float interior = 1.0 - smoothstep(0.68, 1.0, u);
    half4 ink = layer.sample(p - d * (0.32 * interior));
    float lip = (1.0 - smoothstep(0.014, 0.070, abs(u - 0.88))) * (0.54 + 0.46 * sin(d.x / r + phase(t, 6.0)));
    return litTint(ink, half3(0.65h, 0.92h, 1.0h), half(0.34 * lip));
}

static half4 cylinder(float2 p, SwiftUI::Layer layer, float2 center, float s, float t) {
    float turn = 0.40 + phase(t, 8.0);
    float2 axis = float2(cos(turn), sin(turn));
    float2 d = p - center;
    float distance = dot(d, axis) - 0.10 * s * sin(phase(t, 8.0));
    float envelope = 1.0 - smoothstep(0.15, 0.48, abs(distance) / s);
    float dx = clamp(-distance * 0.36 * envelope, -25.0, 25.0);
    half4 ink = layer.sample(p + axis * dx);
    float rib = exp2(-28.0 * pow(abs(distance) / s - 0.28, 2.0)) * envelope;
    return litTint(ink, half3(0.78h, 0.92h, 1.0h), half(0.17 * rib));
}

static half4 prism(float2 p, SwiftUI::Layer layer, float2 center, float s, float t) {
    float lean = 0.26 * sin(phase(t, 6.0));
    float r = clamp(s * 0.49, 26.0, 162.0);
    float2 lens = center + float2(0.27 * s * sin(phase(t, 6.0)), 0.03 * s);
    float2 q = spin((p - lens) / r, -lean);
    float edgeDistance = max(-q.y - 0.74, 0.90 * abs(q.x) + 0.61 * q.y - 0.47);
    float pane = 1.0 - smoothstep(-0.035, 0.13, edgeDistance);
    if (pane <= 0.0) return layer.sample(p);
    float edge = 1.0 - smoothstep(0.025, 0.23, abs(edgeDistance));
    float2 axis = spin(float2(0.92, 0.39), lean);
    float2 bent = p + pane * axis * (9.5 + 4.6 * clamp(q.y, -1.0, 1.0));
    float split = pane * (3.0 + edge * 5.2);
    half4 mid = layer.sample(bent);
    half4 red = layer.sample(bent + axis * split);
    half4 blue = layer.sample(bent - axis * split);
    half alpha = max(mid.a, max(red.a, blue.a) * half(0.72 * pane));
    half3 color = mix(mid.rgb, half3(red.r, mid.g, blue.b), half(0.82 * pane));
    return half4(min(color, half3(alpha)), alpha);
}

static half4 kaleidoscope(float2 p, SwiftUI::Layer layer, float2 center, float s, float t) {
    float2 d = p - center;
    float r = length(d);
    float rim = min(92.0, s * 0.43);
    if (r >= rim || r < 0.001) return layer.sample(p);
    float turn = 0.22 + phase(t, 12.0);
    float wedge = 2.0943951;
    float local = (atan2(d.y, d.x) - turn) / wedge;
    float folded = abs(fract(local + 0.5) - 0.5) * wedge;
    float a = folded + turn;
    half4 inner = layer.sample(center + r * float2(cos(a), sin(a)));
    half blend = half(1.0 - smoothstep(0.71, 1.0, r / rim));
    return mix(layer.sample(p), inner, blend);
}

static half4 honeycomb(float2 p, SwiftUI::Layer layer, float2 center, float s, float t) {
    float pitch = clamp(s * 0.083, 13.0, 26.0);
    float2 lattice = pitch * float2(1.0, 1.7320508);
    float2 world = p - center;
    float2 first = (fract(world / lattice + 0.5) - 0.5) * lattice;
    float2 second = (fract(world / lattice) - 0.5) * lattice;
    float2 cell = dot(first, first) < dot(second, second) ? first : second;
    float2 tile = world - cell;
    float facet = sin(dot(tile / pitch, float2(2.59, 1.67)));
    float light = sin(phase(t, 5.0) + (tile.x + tile.y * 0.61) * 0.039);
    float2 shift = float2(0.88, -0.48) * (7.6 * facet + 3.0 * light) - cell * 0.21;
    half4 ink = layer.sample(p + shift);
    float edge = max(abs(cell.x), dot(abs(cell), float2(0.5, 0.8660254))) / (0.5 * pitch);
    half edgeShade = half(1.0 - 0.17 * smoothstep(0.84, 1.0, edge));
    ink.rgb *= edgeShade;
    return litTint(ink, half3(0.69h, 0.92h, 1.0h), half(0.28 * smoothstep(0.18, 0.98, light)));
}

static half4 lenticular(float2 p, SwiftUI::Layer layer, float2 center, float s, float t) {
    float angle = sin(phase(t, 5.0));
    float pitch = clamp(s * 0.026, 5.0, 9.0);
    float slit = fract((p.x - center.x) / pitch + 0.25);
    float threshold = 0.50 + 0.30 * angle;
    float flip = smoothstep(threshold - 0.11, threshold + 0.11, slit);
    float2 shift = float2(8.2, (slit - 0.5) * 2.8);
    half4 face = mix(layer.sample(p - shift), layer.sample(p + shift), half(flip));
    half rib = half(0.82 + 0.18 * sin(slit * 3.1415927));
    face.rgb *= rib;
    return face;
}
