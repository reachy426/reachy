nonisolated struct RasterGlyphs {
    let pen: GlyphBrush
    let drive: GlyphDrive

    func draw(_ mark: ConsolePreferences.Mark) {
        let tick: Int
        if let index = drive.kickIndex {
            // Each Kick exposes a different held image; no timer advances it between beats.
            tick = switch mark {
            case .foldedPrint: [0, 3, 5, 7][index % 4]
            case .inkStamp, .pinholeFilm: [0, 2, 4, 6][index % 4]
            default: index % 4 * 3
            }
        } else {
            tick = drive.frame(12, over: 2.64)
        }
        GlyphPixels.draw(pen, columns: 17, rows: 13, step: 0.108) { x, y in
            switch mark {
            case .afterimage: echo(x, y, tick)
            case .filmSplice: splice(x, y, tick)
            case .stencil: stencil(x, y, tick)
            case .deadChannel: channel(x, y, tick)
            case .ditherMoon: moon(x, y, tick)
            case .foldedPrint: fold(x, y, tick)
            case .semaphore: flag(x, y, tick)
            case .frameSkip: contact(x, y, tick)
            case .inkStamp: stamp(x, y, tick)
            case .pinholeFilm: exposure(x, y, tick)
            default: .blank
            }
        }
    }

    private func echo(_ x: Int, _ y: Int, _ tick: Int) -> GlyphPixels.Cell {
        let lead = tick < 6 ? tick : 11 - tick
        for i in 0..<3 {
            let at = i * 4 - 4
            let dx = x - at - lead / 3, dy = y + i * 3 - 3
            if abs(dx) <= 2 && abs(dy) <= 2 && abs(dx) + abs(dy) < 4 {
                if i == lead / 2 { return dx == 0 && dy == 0 ? .blank : .accent }
                return i == 0 ? .ink : .ghost
            }
        }
        return .blank
    }

    private func splice(_ x: Int, _ y: Int, _ tick: Int) -> GlyphPixels.Cell {
        guard abs(x) <= 7 else { return .blank }
        let shift = tick / 3 - 1
        let row = x > 0 ? y + shift : y
        guard abs(row) <= 4 && x != -row / 2 else { return .blank }
        if abs(x) == 7 { return (row + 4).isMultiple(of: 2) ? .ink : .blank }
        if abs(row) == 4 || abs(x) == 5 { return .ink }
        if abs(x + row / 2) == 1 { return .accent }
        return abs(x) < 4 && abs(row) <= 2 ? .ghost : .blank
    }

    private func stencil(_ x: Int, _ y: Int, _ tick: Int) -> GlyphPixels.Cell {
        guard abs(x) + abs(y) <= 9 else { return .blank }
        let glass = (x + y * 2 + tick + 24) % 5
        if x == -7 || y == 5 { return .ghost }
        if glass == 0 { return .accent }
        return glass < 3 && (x + 9 - y).isMultiple(of: 2) ? .ink : .blank
    }

    private func channel(_ x: Int, _ y: Int, _ tick: Int) -> GlyphPixels.Cell {
        guard [-4, -2, 0, 1, 3, 5].contains(y) else { return .blank }
        let head = (y * 13 + tick * 7 + 102) % 9 - 4
        let width = 2 + (y * y + tick / 3) % 5
        if (x - head).isMultiple(of: 7) { return .blank }
        if abs(x - head) <= width { return y == 0 ? .accent : .ink }
        return y == 1 && abs(x) <= 6 ? .ghost : .blank
    }

    private func moon(_ x: Int, _ y: Int, _ tick: Int) -> GlyphPixels.Cell {
        let radius = 5 + (tick / 4 == 1 ? 1 : 0)
        guard x * x + y * y < radius * radius else {
            return (x == -7 && y == 3) || (x == 7 && y == -2) ? .ink : .blank
        }
        let terminator = x * 2 + y + (tick < 6 ? tick : 11 - tick) - 2
        if terminator >= 3 { return .ink }
        let dither = (abs(x) % 2 * 2 + abs(y) % 2 + x * x) % 4
        return terminator + dither >= -1 ? (dither == 1 ? .accent : .ghost) : .blank
    }

    private func fold(_ x: Int, _ y: Int, _ tick: Int) -> GlyphPixels.Cell {
        guard abs(x) <= 6 else { return .blank }
        let spine = x - y / 2
        let lift = 3 - abs(5 - tick) / 2
        if spine == 0 && abs(y) <= 5 { return .accent }
        if (-6..<0).contains(spine) && abs(y + 1) <= 4 - abs(spine) / 4 { return .ink }
        if (1...6).contains(spine) && abs(y - 1) <= max(0, lift - spine / 3) {
            return (x + y).isMultiple(of: 3) ? .blank : .ghost
        }
        return .blank
    }

    private func flag(_ x: Int, _ y: Int, _ tick: Int) -> GlyphPixels.Cell {
        if x == -4 && (-5...6).contains(y) || y == 6 && (-6 ... -2).contains(x) { return .ink }
        let z = tick / 2
        let tip = [3, 4, 2, 0, 1, 3][z]
        guard (-3...tip).contains(x) else { return .blank }
        let drop = z < 3 ? 0 : (x + 3) / 2
        let height = 2 + (tip - x) / 3
        guard (0...height).contains(y + 5 - drop) else { return .blank }
        return (x - y).isMultiple(of: 4) ? .ghost : .accent
    }

    private func contact(_ x: Int, _ y: Int, _ tick: Int) -> GlyphPixels.Cell {
        let column = x < 0 ? 0 : 1, row = y < 0 ? 0 : 1
        let dx = abs(x) - 4, dy = abs(y) - 3
        let live = [0, 1, 3, 2][tick / 3] == column + row * 2
        if abs(dx) == 3 && abs(dy) <= 2 || abs(dy) == 2 && abs(dx) <= 3 { return live ? .ink : .ghost }
        return live && abs(dx - dy) <= 1 && abs(dy) < 2 && abs(dx) < 2 ? .accent : .blank
    }

    private func stamp(_ x: Int, _ y: Int, _ tick: Int) -> GlyphPixels.Cell {
        let weight = (tick / 2 + 1) % 4
        guard (-6...6).contains(x) && (-4...4).contains(y) else { return .blank }
        let split = y - x / 2
        let speckle = (x * 17 + y * 13 + 401) % 7
        if abs(split) <= weight && abs(x) >= 2 { return speckle == 3 ? .accent : .blank }
        if (abs(x) == 6 || abs(y) == 4) && speckle > 3 { return .ghost }
        return speckle == 0 ? .blank : .ink
    }

    private func exposure(_ x: Int, _ y: Int, _ tick: Int) -> GlyphPixels.Cell {
        let exposure = [1, 2, 3, 4, 5, 4, 3, 2, 1, 1, 1, 1][tick]
        let d = max(abs(x), abs(y))
        if abs(x) == 7 && (abs(y) == 5 || abs(y) == 4) || abs(y) == 5 && abs(x) == 6 { return .ink }
        if d == exposure && abs(x) != abs(y) { return .accent }
        if d == exposure - 1 && (x + y).isMultiple(of: 2) { return .ghost }
        return x == 0 && y == 0 ? .ink : .blank
    }
}
