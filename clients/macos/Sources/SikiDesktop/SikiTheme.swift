import SwiftUI

enum SikiColor {
    static let paper = Color(red: 0xF5 / 255.0, green: 0xF3 / 255.0, blue: 0xEE / 255.0)
    static let ivory = Color(red: 0xFD / 255.0, green: 0xFC / 255.0, blue: 0xFA / 255.0)
    static let subtle = Color(red: 0xEF / 255.0, green: 0xEC / 255.0, blue: 0xE4 / 255.0)
    static let border = Color(red: 0xE5 / 255.0, green: 0xE0 / 255.0, blue: 0xD5 / 255.0)
    static let borderStrong = Color(red: 0xD4 / 255.0, green: 0xCE / 255.0, blue: 0xC0 / 255.0)

    static let ink = Color(red: 0x17 / 255.0, green: 0x16 / 255.0, blue: 0x14 / 255.0)
    static let inkSecondary = Color(red: 0x57 / 255.0, green: 0x53 / 255.0, blue: 0x4C / 255.0)
    static let inkMuted = Color(red: 0x78 / 255.0, green: 0x73 / 255.0, blue: 0x6A / 255.0)

    static let vermilion = Color(red: 0xC7 / 255.0, green: 0x3E / 255.0, blue: 0x1D / 255.0)
    static let vermilionSoft = Color(red: 0xFB / 255.0, green: 0xEC / 255.0, blue: 0xE7 / 255.0)
    static let vermilionHalo = Color(red: 0xF4 / 255.0, green: 0xD2 / 255.0, blue: 0xC7 / 255.0)

    static let sage = Color(red: 0x16 / 255.0, green: 0x65 / 255.0, blue: 0x47 / 255.0)
    static let sageBg = Color(red: 0xE6 / 255.0, green: 0xF3 / 255.0, blue: 0xEC / 255.0)
    static let sageBorder = Color(red: 0xBF / 255.0, green: 0xE0 / 255.0, blue: 0xCE / 255.0)

    static let slate = Color(red: 0x2B / 255.0, green: 0x4B / 255.0, blue: 0x7C / 255.0)
    static let slateBg = Color(red: 0xEB / 255.0, green: 0xF0 / 255.0, blue: 0xF8 / 255.0)

    static let warning = Color(red: 0xB4 / 255.0, green: 0x53 / 255.0, blue: 0x09 / 255.0)
    static let warningBg = Color(red: 0xFE / 255.0, green: 0xF3 / 255.0, blue: 0xC7 / 255.0)
}

struct SikiCardModifier: ViewModifier {
    var padding: CGFloat = 14

    func body(content: Content) -> some View {
        content
            .padding(padding)
            .background(SikiColor.ivory)
            .overlay(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .stroke(SikiColor.border, lineWidth: 1)
            )
            .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
    }
}

extension View {
    func sikiCard(padding: CGFloat = 14) -> some View {
        modifier(SikiCardModifier(padding: padding))
    }
}

struct SikiBrandBadge: View {
    var size: CGFloat = 24

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: size * 0.28, style: .continuous)
                .fill(SikiColor.ink)
                .frame(width: size, height: size)
            HStack(spacing: size * 0.08) {
                Capsule().fill(Color.white).frame(width: size * 0.085, height: size * 0.24)
                Capsule().fill(Color.white).frame(width: size * 0.085, height: size * 0.48)
                Capsule().fill(Color.white).frame(width: size * 0.085, height: size * 0.34)
                Capsule().fill(Color.white).frame(width: size * 0.085, height: size * 0.18)
            }
        }
    }
}

struct SikiStatusPill: View {
    let text: String
    let isPositive: Bool

    var body: some View {
        HStack(spacing: 5) {
            Circle()
                .fill(isPositive ? SikiColor.sage : SikiColor.warning)
                .frame(width: 6, height: 6)
            Text(text)
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(isPositive ? SikiColor.sage : SikiColor.warning)
        }
        .padding(.horizontal, 9)
        .padding(.vertical, 4)
        .background(isPositive ? SikiColor.sageBg : SikiColor.warningBg)
        .overlay(
            Capsule().stroke(isPositive ? SikiColor.sageBorder : SikiColor.warning.opacity(0.25), lineWidth: 1)
        )
        .clipShape(Capsule())
    }
}
