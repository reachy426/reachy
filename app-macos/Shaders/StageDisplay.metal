#include <metal_stdlib>
#include <SwiftUI/SwiftUI_Metal.h>
using namespace metal;

// Chroma and alpha are kept premultiplied; transparent artwork never lights the background.
static half4 lcd(float2 p, SwiftUI::Layer layer) {
    float2 cell = floor(p / 3.0) * 3.0 + 1.5;
    half4 current = layer.sample(cell);
    half4 ghost = layer.sample(cell + float2(-3, 3));
    half a = max(current.a, ghost.a * 0.22h);
    half3 rgb = current.rgb / max(0.001h, current.a);
    half tone = floor(clamp(dot(rgb, half3(0.21h, 0.74h, 0.05h)), 0.0h, 1.0h) * 3.99h) / 3.0h;
    half3 olive = mix(half3(0.24h, 0.36h, 0.18h), half3(0.73h, 0.88h, 0.48h), tone);
    return half4(olive * a, a);
}

static half4 vhs(float2 p, SwiftUI::Layer layer, float t) {
    float tracking = 1.0 - smoothstep(0.008, 0.055, abs(fract(p.y / 151.0 + 0.10 * t) - 0.78));
    float x = 1.45 * sin(0.06 * p.y + 2.0 * t) + tracking * 7.0 * sin(t * 2.8);
    float2 scan = p + float2(x, 0.6 * sin(t * 2.0));
    half4 base = layer.sample(scan);
    half4 red = layer.sample(scan - float2(3.6 + 1.5 * tracking, 0));
    half4 blue = layer.sample(scan + float2(3.0, 0));
    half a = max(base.a, max(red.a, blue.a) * 0.58h);
    half3 chroma = mix(base.rgb, half3(red.r, base.g, blue.b), 0.65h);
    return half4(min(chroma * (1.0h - half(tracking) * 0.12h), half3(a)), a);
}

static half4 phosphor(float2 p, SwiftUI::Layer layer) {
    half4 core = layer.sample(p);
    half glow = (layer.sample(p + float2(2.4, 0)).a + layer.sample(p - float2(2.4, 0)).a
               + layer.sample(p + float2(0, 2.4)).a + layer.sample(p - float2(0, 2.4)).a) * 0.12h;
    half tail = layer.sample(p + float2(-7, 2)).a * 0.21h;
    half a = max(core.a, max(glow, tail));
    half brightness = max(core.a * 0.85h, glow + tail * 0.42h);
    return half4(min(half3(0.38h, 1.0h, 0.67h) * brightness + core.rgb * 0.11h, half3(a)), a);
}

static half4 arcade(float2 p, SwiftUI::Layer layer) {
    float2 cell = floor(p / 4.0);
    half4 sample = layer.sample((cell + 0.5) * 4.0);
    int2 xy = int2(cell);
    int low = ((xy.x & 1) != (xy.y & 1) ? 2 : 0) + (xy.y & 1);
    int high = ((xy.x & 2) != (xy.y & 2) ? 2 : 0) + ((xy.y >> 1) & 1);
    half threshold = (half(low * 4 + high) + 0.5h) / 16.0h;
    half a = floor(clamp(sample.a, 0.0h, 1.0h) * 5.0h + threshold) / 5.0h;
    half3 rgb = clamp(sample.rgb / max(0.001h, sample.a), 0.0h, 1.0h);
    return half4(floor(rgb * 4.0h + threshold) * (a / 4.0h), a);
}

[[ stitchable ]] half4 stageDisplay(float2 position, SwiftUI::Layer layer, float kind, float time) {
    if (kind == 1.0) return lcd(position, layer);
    if (kind == 2.0) return vhs(position, layer, time);
    if (kind == 3.0) return phosphor(position, layer);
    return arcade(position, layer);
}
