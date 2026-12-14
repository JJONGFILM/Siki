package com.siki.app.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/**
 * Bespoke vector icons drawn with Compose Canvas for Acoustic Paper (zero Material-Icons-Extended bloat).
 */
@Composable
fun SikiBrandMarkIcon(size: Dp = 26.dp, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        drawRoundRect(
            color = SikiTokens.Ink,
            topLeft = Offset.Zero,
            size = Size(w, h),
            cornerRadius = CornerRadius(w * 0.28f, w * 0.28f),
        )
        val stroke = w * 0.085f
        val bars = listOf(
            0.30f to 0.22f,
            0.44f to 0.44f,
            0.58f to 0.32f,
            0.72f to 0.16f,
        )
        for ((xFrac, hFrac) in bars) {
            val half = (h * hFrac) / 2f
            drawLine(
                color = Color.White,
                start = Offset(w * xFrac, h / 2f - half),
                end = Offset(w * xFrac, h / 2f + half),
                strokeWidth = stroke,
                cap = StrokeCap.Round,
            )
        }
    }
}

@Composable
fun SikiMicIcon(color: Color, size: Dp = 24.dp, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val stroke = w * 0.085f
        val capW = w * 0.30f
        val capH = h * 0.42f
        drawRoundRect(
            color = color,
            topLeft = Offset((w - capW) / 2f, h * 0.13f),
            size = Size(capW, capH),
            cornerRadius = CornerRadius(capW / 2f, capW / 2f),
        )
        val arcSize = w * 0.56f
        drawArc(
            color = color,
            startAngle = 0f,
            sweepAngle = 180f,
            useCenter = false,
            topLeft = Offset((w - arcSize) / 2f, h * 0.24f),
            size = Size(arcSize, arcSize * 0.88f),
            style = Stroke(width = stroke, cap = StrokeCap.Round),
        )
        drawLine(
            color = color,
            start = Offset(w / 2f, h * 0.72f),
            end = Offset(w / 2f, h * 0.88f),
            strokeWidth = stroke,
            cap = StrokeCap.Round,
        )
        drawLine(
            color = color,
            start = Offset(w * 0.34f, h * 0.88f),
            end = Offset(w * 0.66f, h * 0.88f),
            strokeWidth = stroke,
            cap = StrokeCap.Round,
        )
    }
}

@Composable
fun SikiPlayIcon(color: Color, size: Dp = 18.dp, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val path = Path().apply {
            moveTo(w * 0.28f, h * 0.18f)
            lineTo(w * 0.82f, h * 0.50f)
            lineTo(w * 0.28f, h * 0.82f)
            close()
        }
        drawPath(path = path, color = color)
    }
}

@Composable
fun SikiStopIcon(color: Color, size: Dp = 18.dp, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val box = w * 0.54f
        drawRoundRect(
            color = color,
            topLeft = Offset((w - box) / 2f, (h - box) / 2f),
            size = Size(box, box),
            cornerRadius = CornerRadius(w * 0.12f, w * 0.12f),
        )
    }
}

@Composable
fun SikiTranscriptsIcon(color: Color, size: Dp = 22.dp, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val stroke = w * 0.085f
        drawRoundRect(
            color = color,
            topLeft = Offset(w * 0.18f, h * 0.14f),
            size = Size(w * 0.64f, h * 0.72f),
            cornerRadius = CornerRadius(w * 0.14f, w * 0.14f),
            style = Stroke(width = stroke),
        )
        drawLine(color, Offset(w * 0.32f, h * 0.36f), Offset(w * 0.68f, h * 0.36f), stroke, StrokeCap.Round)
        drawLine(color, Offset(w * 0.32f, h * 0.52f), Offset(w * 0.68f, h * 0.52f), stroke, StrokeCap.Round)
        drawLine(color, Offset(w * 0.32f, h * 0.68f), Offset(w * 0.54f, h * 0.68f), stroke, StrokeCap.Round)
    }
}

@Composable
fun SikiSettingsIcon(color: Color, size: Dp = 22.dp, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val stroke = w * 0.085f
        drawLine(color, Offset(w * 0.16f, h * 0.28f), Offset(w * 0.84f, h * 0.28f), stroke, StrokeCap.Round)
        drawCircle(color, radius = w * 0.10f, center = Offset(w * 0.36f, h * 0.28f))

        drawLine(color, Offset(w * 0.16f, h * 0.54f), Offset(w * 0.84f, h * 0.54f), stroke, StrokeCap.Round)
        drawCircle(color, radius = w * 0.10f, center = Offset(w * 0.66f, h * 0.54f))

        drawLine(color, Offset(w * 0.16f, h * 0.80f), Offset(w * 0.84f, h * 0.80f), stroke, StrokeCap.Round)
        drawCircle(color, radius = w * 0.10f, center = Offset(w * 0.44f, h * 0.80f))
    }
}

@Composable
fun SikiRefreshIcon(color: Color, size: Dp = 20.dp, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val stroke = w * 0.095f
        val pad = w * 0.18f
        drawArc(
            color = color,
            startAngle = -55f,
            sweepAngle = 290f,
            useCenter = false,
            topLeft = Offset(pad, pad),
            size = Size(w - pad * 2f, h - pad * 2f),
            style = Stroke(width = stroke, cap = StrokeCap.Round),
        )
        val arrow = Path().apply {
            moveTo(w * 0.64f, h * 0.14f)
            lineTo(w * 0.82f, h * 0.27f)
            lineTo(w * 0.63f, h * 0.36f)
        }
        drawPath(
            path = arrow,
            color = color,
            style = Stroke(width = stroke, cap = StrokeCap.Round, join = StrokeJoin.Round),
        )
    }
}

@Composable
fun SikiChevronIcon(expanded: Boolean, color: Color, size: Dp = 18.dp, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val stroke = w * 0.10f
        val path = Path().apply {
            if (expanded) {
                moveTo(w * 0.24f, h * 0.62f)
                lineTo(w * 0.50f, h * 0.36f)
                lineTo(w * 0.76f, h * 0.62f)
            } else {
                moveTo(w * 0.24f, h * 0.38f)
                lineTo(w * 0.50f, h * 0.64f)
                lineTo(w * 0.76f, h * 0.38f)
            }
        }
        drawPath(
            path = path,
            color = color,
            style = Stroke(width = stroke, cap = StrokeCap.Round, join = StrokeJoin.Round),
        )
    }
}

@Composable
fun SikiPersonIcon(color: Color, size: Dp = 15.dp, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val stroke = w * 0.095f
        drawCircle(
            color = color,
            radius = w * 0.18f,
            center = Offset(w * 0.50f, h * 0.32f),
            style = Stroke(width = stroke),
        )
        drawArc(
            color = color,
            startAngle = 190f,
            sweepAngle = 160f,
            useCenter = false,
            topLeft = Offset(w * 0.18f, h * 0.56f),
            size = Size(w * 0.64f, h * 0.44f),
            style = Stroke(width = stroke, cap = StrokeCap.Round),
        )
    }
}

@Composable
fun SikiPeopleIcon(color: Color, size: Dp = 15.dp, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val stroke = w * 0.09f
        drawCircle(color, radius = w * 0.14f, center = Offset(w * 0.36f, h * 0.34f), style = Stroke(width = stroke))
        drawArc(
            color = color,
            startAngle = 195f,
            sweepAngle = 150f,
            useCenter = false,
            topLeft = Offset(w * 0.12f, h * 0.56f),
            size = Size(w * 0.48f, h * 0.40f),
            style = Stroke(width = stroke, cap = StrokeCap.Round),
        )
        drawCircle(color, radius = w * 0.12f, center = Offset(w * 0.68f, h * 0.38f), style = Stroke(width = stroke))
        drawArc(
            color = color,
            startAngle = 210f,
            sweepAngle = 125f,
            useCenter = false,
            topLeft = Offset(w * 0.50f, h * 0.58f),
            size = Size(w * 0.40f, h * 0.36f),
            style = Stroke(width = stroke, cap = StrokeCap.Round),
        )
    }
}

@Composable
fun SikiEditIcon(color: Color, size: Dp = 13.dp, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val stroke = w * 0.10f
        val path = Path().apply {
            moveTo(w * 0.22f, h * 0.78f)
            lineTo(w * 0.30f, h * 0.54f)
            lineTo(w * 0.68f, h * 0.16f)
            lineTo(w * 0.84f, h * 0.32f)
            lineTo(w * 0.46f, h * 0.70f)
            close()
        }
        drawPath(
            path = path,
            color = color,
            style = Stroke(width = stroke, cap = StrokeCap.Round, join = StrokeJoin.Round),
        )
    }
}

@Composable
fun SikiCheckIcon(color: Color, size: Dp = 14.dp, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val stroke = w * 0.12f
        val path = Path().apply {
            moveTo(w * 0.20f, h * 0.52f)
            lineTo(w * 0.42f, h * 0.74f)
            lineTo(w * 0.82f, h * 0.28f)
        }
        drawPath(
            path = path,
            color = color,
            style = Stroke(width = stroke, cap = StrokeCap.Round, join = StrokeJoin.Round),
        )
    }
}

@Composable
fun SikiSparkIcon(color: Color, size: Dp = 15.dp, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val stroke = w * 0.095f
        val path = Path().apply {
            moveTo(w * 0.50f, h * 0.14f)
            lineTo(w * 0.60f, h * 0.40f)
            lineTo(w * 0.86f, h * 0.50f)
            lineTo(w * 0.60f, h * 0.60f)
            lineTo(w * 0.50f, h * 0.86f)
            lineTo(w * 0.40f, h * 0.60f)
            lineTo(w * 0.14f, h * 0.50f)
            lineTo(w * 0.40f, h * 0.40f)
            close()
        }
        drawPath(
            path = path,
            color = color,
            style = Stroke(width = stroke, join = StrokeJoin.Round),
        )
    }
}

@Composable
fun SikiWaveIcon(color: Color, size: Dp = 15.dp, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val stroke = w * 0.10f
        val path = Path().apply {
            moveTo(w * 0.12f, h * 0.52f)
            lineTo(w * 0.28f, h * 0.52f)
            lineTo(w * 0.40f, h * 0.22f)
            lineTo(w * 0.56f, h * 0.78f)
            lineTo(w * 0.70f, h * 0.42f)
            lineTo(w * 0.88f, h * 0.52f)
        }
        drawPath(
            path = path,
            color = color,
            style = Stroke(width = stroke, cap = StrokeCap.Round, join = StrokeJoin.Round),
        )
    }
}

@Composable
fun SikiShieldIcon(color: Color, size: Dp = 15.dp, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val stroke = w * 0.095f
        val path = Path().apply {
            moveTo(w * 0.50f, h * 0.14f)
            lineTo(w * 0.82f, h * 0.26f)
            lineTo(w * 0.82f, h * 0.54f)
            quadraticTo(w * 0.82f, h * 0.78f, w * 0.50f, h * 0.88f)
            quadraticTo(w * 0.18f, h * 0.78f, w * 0.18f, h * 0.54f)
            lineTo(w * 0.18f, h * 0.26f)
            close()
        }
        drawPath(
            path = path,
            color = color,
            style = Stroke(width = stroke, join = StrokeJoin.Round),
        )
    }
}

@Composable
fun SikiQrIcon(color: Color, size: Dp = 15.dp, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val stroke = w * 0.095f
        val box = w * 0.28f
        val r = CornerRadius(w * 0.06f, w * 0.06f)
        drawRoundRect(color, Offset(w * 0.14f, h * 0.14f), Size(box, box), r, style = Stroke(stroke))
        drawRoundRect(color, Offset(w * 0.58f, h * 0.14f), Size(box, box), r, style = Stroke(stroke))
        drawRoundRect(color, Offset(w * 0.14f, h * 0.58f), Size(box, box), r, style = Stroke(stroke))
        drawRect(color, Offset(w * 0.58f, h * 0.58f), Size(w * 0.12f, h * 0.12f))
        drawRect(color, Offset(w * 0.74f, h * 0.74f), Size(w * 0.12f, h * 0.12f))
        drawRect(color, Offset(w * 0.74f, h * 0.58f), Size(w * 0.12f, h * 0.12f))
    }
}
