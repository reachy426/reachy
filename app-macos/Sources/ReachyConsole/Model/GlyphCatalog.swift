nonisolated extension ConsolePreferences.Mark {
    nonisolated enum Category: CaseIterable, Identifiable {
        case paired, single, geometry, instrument, space, living, raster, kinetic

        var id: Self { self }
        var title: String {
            switch self {
            case .paired: "双眼"
            case .single: "单眼"
            case .geometry: "几何"
            case .instrument: "仪表"
            case .space: "太空"
            case .living: "微生"
            case .raster: "残帧"
            case .kinetic: "失衡"
            }
        }

        var marks: [ConsolePreferences.Mark] {
            ConsolePreferences.Mark.allCases.filter { $0.category == self }
        }
    }

    var category: Category {
        switch self {
        case .dots, .twinEyes, .twinCapsules, .twinHollows, .twinCrescents,
             .twinPixels, .twinAsymmetry, .sleepCross, .twinEclipse, .twinReeds: .paired
        case .almondEye, .catEye, .irisEye, .scanEye, .radarEye, .dotEye,
             .crescentEye, .facetEye, .lensEye, .eyePinhole: .single
        case .fractured, .circle, .echo, .wave, .ribbon, .ink, .orbit, .prism, .lattice, .parallax: .geometry
        case .spectrum, .telegraph, .needle, .shutter, .helix, .arcTree, .magnetic, .shuttle, .bellows, .pixelFocus: .instrument
        case .starGate, .terrain, .docking, .uplink, .transfer, .tomogram, .synapse, .lunarRelay, .registry, .celCockpit: .space
        case .mitosis, .mycelium, .jellyVeil, .pollen, .diatom, .shedSkin,
             .coilingFern, .dropletWalk, .murmuration, .tidePool: .living
        case .afterimage, .filmSplice, .stencil, .deadChannel, .ditherMoon, .foldedPrint,
             .semaphore, .frameSkip, .inkStamp, .pinholeFilm: .raster
        case .counterweight, .domino, .flywheel, .escapement, .hangingYoke, .ratchetLatch,
             .marbleTrack, .foldLever, .dropPress, .overstack: .kinetic
        }
    }

    var usesSharedPose: Bool {
        switch category {
        case .geometry, .space: true
        default: self == .dots
        }
    }

    var hasIdleMotion: Bool { !usesSharedPose && self != .sleepCross && category != .instrument }
    var isCompactEye: Bool { self != .dots && (category == .single || category == .paired) }

    var title: String {
        switch self {
        case .fractured: "撕裂环"
        case .circle: "极简圆"
        case .echo: "双环回声"
        case .wave: "水平声线"
        case .dots: "双点脉冲"
        case .ribbon: "柔带"
        case .ink: "墨环"
        case .orbit: "光轨"
        case .prism: "折面"
        case .lattice: "干涉格"
        case .spectrum: "频谱柱"
        case .telegraph: "电报码"
        case .needle: "机械表针"
        case .shutter: "六叶快门"
        case .helix: "双螺旋"
        case .arcTree: "电弧树"
        case .magnetic: "磁砂"
        case .shuttle: "导轨梭"
        case .bellows: "手风琴折页"
        case .parallax: "视差窗"
        case .starGate: "狭缝星门"
        case .terrain: "地形光台"
        case .docking: "对接信标"
        case .uplink: "火星上行"
        case .transfer: "转移轨道"
        case .tomogram: "断层扫描"
        case .synapse: "突触图"
        case .lunarRelay: "月面中继"
        case .registry: "身份条码"
        case .pixelFocus: "点阵焦点"
        case .celCockpit: "赛璐珞座舱"
        case .almondEye: "一线醒"
        case .twinEyes: "陶釉双瞳"
        case .catEye: "猫瞳"
        case .irisEye: "虹膜折扇"
        case .scanEye: "纸窗"
        case .radarEye: "余光"
        case .dotEye: "点阵眼"
        case .crescentEye: "月牙眼"
        case .facetEye: "拓印眼"
        case .lensEye: "镜头眼"
        case .eyePinhole: "针孔"
        case .twinCapsules: "胶囊双点"
        case .twinHollows: "空心双点"
        case .twinCrescents: "月牙双点"
        case .twinPixels: "像素双点"
        case .twinAsymmetry: "大小眼"
        case .sleepCross: "迷糊下线"
        case .twinEclipse: "双蚀"
        case .twinReeds: "双笔"
        case .mitosis: "母泡分裂"
        case .mycelium: "菌丝取径"
        case .jellyVeil: "水母帘"
        case .pollen: "散粉"
        case .diatom: "硅藻舟"
        case .shedSkin: "蜕壳"
        case .coilingFern: "卷蕨"
        case .dropletWalk: "珠行"
        case .murmuration: "惊群"
        case .tidePool: "潮池"
        case .afterimage: "余帧"
        case .filmSplice: "剪接"
        case .stencil: "漏印"
        case .deadChannel: "断讯"
        case .ditherMoon: "抖点月"
        case .foldedPrint: "折光片"
        case .semaphore: "格旗"
        case .frameSkip: "跳格"
        case .inkStamp: "墨锈"
        case .pinholeFilm: "暗房显影"
        case .counterweight: "配重"
        case .domino: "倒伏"
        case .flywheel: "飞锤"
        case .escapement: "擒纵"
        case .hangingYoke: "迟摆"
        case .ratchetLatch: "棘止"
        case .marbleTrack: "滚珠槽"
        case .foldLever: "折铰"
        case .dropPress: "落锤"
        case .overstack: "倾垛"
        }
    }
}
