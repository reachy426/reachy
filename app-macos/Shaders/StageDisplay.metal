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

static float phase(float time, float period) { return time * 6.2831853 / period; }

static float2 spin(float2 p, float a) {
    float s = sin(a), c = cos(a);
    return float2(c * p.x - s * p.y, s * p.x + c * p.y);
}

static half4 litTint(half4 ink, half3 tint, half amount) {
    half brightness = max(ink.r, max(ink.g, ink.b));
    return half4(mix(ink.rgb, tint * brightness, amount), ink.a);
}

static half4 tube(float2 p, SwiftUI::Layer layer, float4 frame, float t) {
    float2 uv = (p - frame.xy) / frame.zw;
    float2 d = uv - 0.5;
    float2 bend = clamp((p - (frame.xy + frame.zw * 0.5)) * (0.095 * dot(d, d)), -5.0, 5.0);
    half4 main = layer.sample(p + bend);
    half4 tail = layer.sample(p + bend - float2(0, 1.65));
    half alpha = max(main.a, tail.a * 0.23h);
    half3 phosphor = main.rgb * 0.92h + tail.rgb * 0.18h;
    float raster = 1.0 - 0.19 * (1.0 - smoothstep(0.025, 0.30, abs(fract(p.y / 3.6) - 0.5)));
    float wake = fract(t / 3.0 + 0.22 - uv.y);
    float sweepHead = 1.0 - smoothstep(0.006, 0.046, min(wake, 1.0 - wake));
    float sweepTail = smoothstep(0.014, 0.057, wake) * (1.0 - smoothstep(0.075, 0.21, wake));
    half gain = half(raster * (1.0 + 0.12 * sweepHead - 0.23 * sweepTail));
    return half4(min(phosphor * gain, half3(alpha)), alpha);
}

#include "StageLenses.h"
#include "StageMaterials.h"

[[ stitchable ]] half4 stageDisplay(float2 position, SwiftUI::Layer layer, float4 bounds,
                                     float kind, float time, float hit) {
    bounds.zw = max(bounds.zw, float2(1.0));
    float2 center = bounds.xy + bounds.zw * 0.5;
    float shortSide = min(bounds.z, bounds.w);
    switch (int(kind)) {
        case 1: return lcd(position, layer);
        case 2: return vhs(position, layer, time);
        case 3: return phosphor(position, layer);
        case 4: return arcade(position, layer);
        case 5: return tube(position, layer, bounds, time);
        case 6: return loupe(position, layer, center, shortSide, time);
        case 7: return cylinder(position, layer, center, shortSide, time);
        case 8: return prism(position, layer, center, shortSide, time);
        case 9: return kaleidoscope(position, layer, center, shortSide, time);
        case 10: return honeycomb(position, layer, center, shortSide, time);
        case 11: return lenticular(position, layer, center, shortSide, time);
        case 12: return water(position, layer, center, shortSide, time);
        case 13: return jelly(position, layer, center, shortSide, time, hit);
        case 14: return frost(position, layer, center, shortSide, time);
        case 15: return iridescent(position, layer, center, shortSide, time);
        default: return layer.sample(position);
    }
}
