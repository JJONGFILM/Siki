import SwiftUI

enum SikiColor {
    static let canvas = Color(red: 0xF5 / 255.0, green: 0xF3 / 255.0, blue: 0xEE / 255.0)
    static let surface = Color(red: 0xFD / 255.0, green: 0xFC / 255.0, blue: 0xFA / 255.0)
    static let subtle = Color(red: 0xEF / 255.0, green: 0xEC / 255.0, blue: 0xE4 / 255.0)
    static let stone = Color(red: 0xE8 / 255.0, green: 0xE4 / 255.0, blue: 0xDA / 255.0)
    static let border = Color(red: 0xE5 / 255.0, green: 0xE0 / 255.0, blue: 0xD5 / 255.0)
    static let borderStrong = Color(red: 0xD4 / 255.0, green: 0xCE / 255.0, blue: 0xC0 / 255.0)

    static let ink = Color(red: 0x17 / 255.0, green: 0x16 / 255.0, blue: 0x14 / 255.0)
    static let inkSecondary = Color(red: 0x57 / 255.0, green: 0x53 / 255.0, blue: 0x4C / 255.0)
    static let inkMuted = Color(red: 0x78 / 255.0, green: 0x73 / 255.0, blue: 0x6A / 255.0)
    static let inkFaded = Color(red: 0xA3 / 255.0, green: 0x9E / 255.0, blue: 0x94 / 255.0)

    static let accent = Color(red: 0xC7 / 255.0, green: 0x3E / 255.0, blue: 0x1D / 255.0)
    static let accentLight = Color(red: 0xDF / 255.0, green: 0x52 / 255.0, blue: 0x30 / 255.0)
    static let accentRim = Color(red: 0xA4 / 255.0, green: 0x30 / 255.0, blue: 0x15 / 255.0)
    static let accentSoft = Color(red: 0xFB / 255.0, green: 0xEC / 255.0, blue: 0xE7 / 255.0)
    static let accentHalo = Color(red: 0xF4 / 255.0, green: 0xD2 / 255.0, blue: 0xC7 / 255.0)

    static let pausedCore = Color(red: 0x17 / 255.0, green: 0x16 / 255.0, blue: 0x14 / 255.0)
    static let pausedRim = Color(red: 0x2D / 255.0, green: 0x2B / 255.0, blue: 0x28 / 255.0)

    static let sage = Color(red: 0x16 / 255.0, green: 0x65 / 255.0, blue: 0x47 / 255.0)
    static let sageBg = Color(red: 0xE6 / 255.0, green: 0xF3 / 255.0, blue: 0xEC / 255.0)
    static let sageBorder = Color(red: 0xBF / 255.0, green: 0xE0 / 255.0, blue: 0xCE / 255.0)

    static let slate = Color(red: 0x2B / 255.0, green: 0x4B / 255.0, blue: 0x7C / 255.0)
    static let slateBg = Color(red: 0xEB / 255.0, green: 0xF0 / 255.0, blue: 0xF8 / 255.0)
    static let slateBorder = Color(red: 0xCB / 255.0, green: 0xD8 / 255.0, blue: 0xEC / 255.0)

    static let warning = Color(red: 0xB4 / 255.0, green: 0x53 / 255.0, blue: 0x09 / 255.0)
    static let warningBg = Color(red: 0xFE / 255.0, green: 0xF3 / 255.0, blue: 0xC7 / 255.0)
    static let warningBorder = Color(red: 0xFD / 255.0, green: 0xE6 / 255.0, blue: 0x8A / 255.0)
}

struct SikiBrandMark: View {
    var size: CGFloat = 26

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: size * 0.28, style: .continuous)
                .fill(SikiColor.ink)
                .frame(width: size, height: size)
            HStack(spacing: size * 0.08) {
                Capsule().fill(Color.white).frame(width: size * 0.085, height: size * 0.22)
                Capsule().fill(Color.white).frame(width: size * 0.085, height: size * 0.44)
                Capsule().fill(Color.white).frame(width: size * 0.085, height: size * 0.32)
                Capsule().fill(Color.white).frame(width: size * 0.085, height: size * 0.16)
            }
        }
    }
}

struct AcousticPrecisionOrb: View {
    let isActiveListening: Bool
    let speechProbability: Float
    let onTap: () -> Void

    @State private var pulsing = false

    var body: some View {
        ZStack {
            // 12-Tick Precision Analog Dial + Symmetric Active Arcs
            Canvas { ctx, size in
                let center = CGPoint(x: size.width / 2, y: size.height / 2)
                let outerR = min(size.width, size.height) * 0.47
                let innerR = min(size.width, size.height) * 0.385

                ctx.stroke(
                    Path(ellipseIn: CGRect(x: center.x - outerR, y: center.y - outerR, width: outerR * 2, height: outerR * 2)),
                    with: .color(SikiColor.border),
                    lineWidth: 1
                )
                ctx.stroke(
                    Path(ellipseIn: CGRect(x: center.x - innerR, y: center.y - innerR, width: innerR * 2, height: innerR * 2)),
                    with: .color(SikiColor.borderStrong.opacity(0.55)),
                    lineWidth: 1
                )

                for i in 0..<12 {
                    let angle = (Double(i) * 30.0 - 90.0) * .pi / 180.0
                    let isCardinal = i % 3 == 0
                    let tickLen: CGFloat = isCardinal ? 8 : 5
                    var tick = Path()
                    tick.move(to: CGPoint(x: center.x + outerR * cos(angle), y: center.y + outerR * sin(angle)))
                    tick.addLine(to: CGPoint(x: center.x + (outerR - tickLen) * cos(angle), y: center.y + (outerR - tickLen) * sin(angle)))
                    ctx.stroke(
                        tick,
                        with: .color(isCardinal ? SikiColor.inkFaded : SikiColor.borderStrong),
                        style: StrokeStyle(lineWidth: isCardinal ? 1.5 : 1, lineCap: .round)
                    )
                }

                if isActiveListening {
                    let arcR = outerR - 5
                    let sweep = 58.0 + Double(speechProbability) * 18.0
                    for startDeg in [-90.0, 90.0] {
                        var arc = Path()
                        arc.addArc(
                            center: center,
                            radius: arcR,
                            startAngle: .degrees(startDeg),
                            endAngle: .degrees(startDeg + sweep),
                            clockwise: false
                        )
                        ctx.stroke(
                            arc,
                            with: .color(SikiColor.accent.opacity(0.85)),
                            style: StrokeStyle(lineWidth: 2, lineCap: .round)
                        )
                    }
                }
            }
            .frame(width: 204, height: 204)

            if isActiveListening {
                Circle()
                    .fill(SikiColor.accentHalo.opacity(0.45))
                    .frame(width: 144, height: 144)
                    .scaleEffect(pulsing ? 1.04 : 0.96)
                    .animation(.easeInOut(duration: 2.2).repeatForever(autoreverses: true), value: pulsing)
                    .onAppear { pulsing = true }
                    .onDisappear { pulsing = false }
            }

            Button(action: onTap) {
                ZStack {
                    Circle()
                        .fill(
                            RadialGradient(
                                colors: isActiveListening
                                    ? [SikiColor.accentLight, SikiColor.accentRim]
                                    : [SikiColor.pausedRim, SikiColor.pausedCore],
                                center: UnitPoint(x: 0.38, y: 0.30),
                                startRadius: 8,
                                endRadius: 72
                            )
                        )
                        .frame(width: 120, height: 120)
                        .overlay(
                            Circle().stroke(Color.white.opacity(0.22), lineWidth: 1.5)
                        )
                        .shadow(
                            color: (isActiveListening ? SikiColor.accentRim : SikiColor.pausedCore).opacity(0.32),
                            radius: isActiveListening ? 14 : 8,
                            y: 6
                        )

                    Image(systemName: "mic.fill")
                        .font(.system(size: 36, weight: .semibold))
                        .foregroundStyle(Color.white)
                }
            }
            .buttonStyle(.plain)
            .accessibilityLabel(isActiveListening ? "녹음 일시정지" : "상시 녹음 시작")
        }
    }
}

struct VoiceprintMiniWaveform: View {
    let enrolled: Bool
    private let heights: [CGFloat] = [0.28, 0.55, 0.38, 0.86, 0.64, 1.0, 0.52, 0.78, 0.42, 0.66, 0.30]

    var body: some View {
        HStack(spacing: 2.5) {
            ForEach(Array(heights.enumerated()), id: \.offset) { idx, frac in
                Capsule()
                    .fill((enrolled ? SikiColor.sage : SikiColor.borderStrong).opacity(idx % 2 == 0 ? 0.55 : 0.95))
                    .frame(width: 2.5, height: 18 * frac)
            }
        }
        .frame(height: 18)
    }
}
