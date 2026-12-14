package com.siki.app.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

/**
 * Acoustic Paper design system tokens (Gemini 4 Neon direction).
 * Warm paper canvas + tactile analog hardware precision + WCAG AA+ contrast.
 */
object SikiTokens {
    val Canvas = Color(0xFFF5F3EE)        // Paper
    val Surface = Color(0xFFFDFCFA)       // Ivory
    val SurfaceSubtle = Color(0xFFEFECE4)
    val SurfaceStone = Color(0xFFE8E4DA)
    val Border = Color(0xFFE5E0D5)
    val BorderStrong = Color(0xFFD4CEC0)

    val Ink = Color(0xFF171614)           // Sumi Ink
    val InkSecondary = Color(0xFF57534C)
    val InkMuted = Color(0xFF78736A)
    val InkFaded = Color(0xFFA39E94)

    val Accent = Color(0xFFC73E1D)        // Vermilion
    val AccentLight = Color(0xFFDF5230)
    val AccentRim = Color(0xFFA43015)
    val AccentSoft = Color(0xFFFBECE7)
    val AccentHalo = Color(0xFFF4D2C7)
    val AccentHaloOuter = Color(0x6BF4D2C7)
    val MeterWarm = Color(0xFFE07A61)

    val PausedCore = Color(0xFF171614)
    val PausedRim = Color(0xFF2D2B28)

    val Sage = Color(0xFF166547)
    val SageBg = Color(0xFFE6F3EC)
    val SageBorder = Color(0xFFBFE0CE)

    val Slate = Color(0xFF2B4B7C)
    val SlateBg = Color(0xFFEBF0F8)
    val SlateBorder = Color(0xFFCBD8EC)

    val Warning = Color(0xFFB45309)
    val WarningBg = Color(0xFFFEF3C7)
    val WarningBorder = Color(0xFFFDE68A)
}

private val SikiLightColorScheme = lightColorScheme(
    primary = SikiTokens.Ink,
    onPrimary = Color.White,
    secondary = SikiTokens.Accent,
    onSecondary = Color.White,
    background = SikiTokens.Canvas,
    onBackground = SikiTokens.Ink,
    surface = SikiTokens.Surface,
    onSurface = SikiTokens.Ink,
    surfaceVariant = SikiTokens.SurfaceSubtle,
    onSurfaceVariant = SikiTokens.InkSecondary,
    outline = SikiTokens.Border,
    outlineVariant = SikiTokens.BorderStrong,
)

private val SikiTypography = Typography(
    headlineMedium = TextStyle(
        fontSize = 23.sp,
        lineHeight = 28.sp,
        fontWeight = FontWeight.Bold,
        letterSpacing = (-0.5).sp,
        color = SikiTokens.Ink,
    ),
    titleLarge = TextStyle(
        fontSize = 20.sp,
        lineHeight = 26.sp,
        fontWeight = FontWeight.Bold,
        letterSpacing = (-0.4).sp,
        color = SikiTokens.Ink,
    ),
    titleMedium = TextStyle(
        fontSize = 15.5.sp,
        lineHeight = 21.sp,
        fontWeight = FontWeight.SemiBold,
        letterSpacing = (-0.2).sp,
        color = SikiTokens.Ink,
    ),
    titleSmall = TextStyle(
        fontSize = 14.sp,
        lineHeight = 19.sp,
        fontWeight = FontWeight.SemiBold,
        color = SikiTokens.Ink,
    ),
    bodyLarge = TextStyle(
        fontSize = 14.5.sp,
        lineHeight = 21.sp,
        fontWeight = FontWeight.Normal,
        color = SikiTokens.Ink,
    ),
    bodyMedium = TextStyle(
        fontSize = 13.5.sp,
        lineHeight = 19.sp,
        fontWeight = FontWeight.Normal,
        color = SikiTokens.InkSecondary,
    ),
    bodySmall = TextStyle(
        fontSize = 12.sp,
        lineHeight = 17.sp,
        fontWeight = FontWeight.Normal,
        color = SikiTokens.InkMuted,
    ),
    labelLarge = TextStyle(
        fontSize = 13.sp,
        lineHeight = 18.sp,
        fontWeight = FontWeight.SemiBold,
    ),
    labelMedium = TextStyle(
        fontSize = 12.sp,
        lineHeight = 16.sp,
        fontWeight = FontWeight.Medium,
        color = SikiTokens.InkSecondary,
    ),
    labelSmall = TextStyle(
        fontSize = 11.sp,
        lineHeight = 14.sp,
        fontWeight = FontWeight.Medium,
        color = SikiTokens.InkMuted,
    ),
)

@Composable
fun SikiTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = SikiLightColorScheme,
        typography = SikiTypography,
        content = content,
    )
}
