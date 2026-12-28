package com.hanoiselfnav.app;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.DashPathEffect;
import android.graphics.Paint;
import android.graphics.Path;
import android.util.AttributeSet;
import android.view.View;

import com.hanoiselfnav.nav.LaneAdvisor;
import com.hanoiselfnav.nav.Route;

/** Draws arrows: either the lanes before a junction (use the bright ones), or one large turn arrow. */
public final class LaneView extends View {
    private final Paint pen = new Paint(Paint.ANTI_ALIAS_FLAG), fill = new Paint(Paint.ANTI_ALIAS_FLAG), edge = new Paint(Paint.ANTI_ALIAS_FLAG);
    private LaneAdvisor.Lanes lanes;
    private Route.Turn turn;

    public LaneView(Context c, AttributeSet a) {
        super(c, a);
        pen.setStyle(Paint.Style.STROKE);
        pen.setStrokeCap(Paint.Cap.ROUND);
        pen.setStrokeJoin(Paint.Join.ROUND);
        edge.setStyle(Paint.Style.STROKE);
        edge.setColor(0x99FFFFFF);
    }

    void show(LaneAdvisor.Lanes l) {
        lanes = l;
        turn = null;
        setVisibility(l == null ? GONE : VISIBLE);
        if (l != null) setContentDescription(l.text());
        requestLayout();
        invalidate();
    }

    void show(Route.Turn t) {
        turn = t;
        lanes = null;
        invalidate();
    }

    @Override
    protected void onMeasure(int w, int h) {
        int height = MeasureSpec.getSize(h);
        int width = lanes == null ? height : Math.min(MeasureSpec.getSize(w), Math.round(lanes.use.length * height * 0.85f));
        setMeasuredDimension(width, height);
    }

    @Override
    protected void onDraw(Canvas c) {
        float h = getHeight();
        if (turn != null) {
            arrow(c, h / 2, h, direction(turn), Color.WHITE);
            return;
        }
        if (lanes == null) return;
        int n = lanes.use.length;
        float w = getWidth() / (float) n;
        for (int i = 0; i < n; i++) {
            fill.setColor(lanes.use[i] ? Color.WHITE : 0x40000000);
            c.drawRoundRect(i * w + 2, 2, (i + 1) * w - 2, h - 2, h * 0.12f, h * 0.12f, fill);
            String mark = i < lanes.turns.length ? lanes.turns[i] : "";
            String[] marks = mark.isEmpty() ? new String[]{lanes.mapped || !lanes.use[i] ? "through" : lanes.kind} : mark.split(";");
            for (String m : marks) arrow(c, i * w + w / 2, h, m, lanes.use[i] ? getContext().getColor(R.color.plate) : 0x99FFFFFF);
        }
        // Dashes between lanes, dashed frame when the advice is worked out rather than read from the map.
        edge.setStrokeWidth(h * 0.03f);
        edge.setPathEffect(new DashPathEffect(new float[]{h * 0.12f, h * 0.1f}, 0));
        if (!lanes.mapped) c.drawRoundRect(2, 2, getWidth() - 2, h - 2, h * 0.12f, h * 0.12f, edge);
    }

    private static String direction(Route.Turn t) {
        switch (t) {
            case LEFT: return "left";
            case RIGHT: return "right";
            case SLIGHT_LEFT: return "slight_left";
            case SLIGHT_RIGHT: return "slight_right";
            case UTURN: return "reverse";
            case ROUNDABOUT: return "roundabout";
            case ARRIVE: return "arrive";
            default: return "through";
        }
    }

    private void arrow(Canvas c, float x, float h, String kind, int color) {
        pen.setColor(color);
        pen.setStrokeWidth(h * (turn != null ? 0.115f : 0.085f));
        fill.setColor(color);
        Path p = new Path();
        float top = h * 0.2f, bottom = h * 0.8f, side = h * 0.2f, endX = x, endY = top, dx = 0, dy = -1;
        if (kind.equals("arrive")) {
            c.drawCircle(x, h * 0.38f, h * 0.17f, pen);
            c.drawLine(x, h * 0.55f, x, bottom, pen);
            return;
        }
        if (kind.equals("roundabout")) {
            c.drawCircle(x, h * 0.45f, h * 0.18f, pen);
            c.drawLine(x, h * 0.63f, x, h * 0.86f, pen);
            head(c, x + h * 0.19f, h * 0.36f, 0, -1, h);
            return;
        }
        float sign = kind.contains("left") || kind.equals("reverse") ? -1 : kind.contains("right") ? 1 : 0;
        p.moveTo(x, bottom);
        if (kind.equals("reverse") || kind.equals("uturn")) {
            p.moveTo(x + side / 2, bottom);
            p.lineTo(x + side / 2, h * 0.4f);
            p.cubicTo(x + side / 2, top, x - side / 2, top, x - side / 2, h * 0.4f);
            endX = x - side / 2;
            endY = h * 0.6f;
            dy = 1;
        } else if (sign != 0 && (kind.startsWith("slight") || kind.startsWith("merge"))) {
            p.lineTo(x, h * 0.55f);
            endX = x + sign * side * 0.9f;
            endY = h * 0.3f;
            dx = sign * 0.6f;
            dy = -0.8f;
        } else if (sign != 0) {
            p.lineTo(x, h * 0.42f);
            endX = x + sign * side * 0.9f;
            endY = h * 0.42f;
            dx = sign;
            dy = 0;
        }
        p.lineTo(endX, endY);
        c.drawPath(p, pen);
        head(c, endX, endY, dx, dy, h);
    }

    private void head(Canvas c, float x, float y, float dx, float dy, float h) {
        float s = h * (turn != null ? 0.18f : 0.14f);
        Path t = new Path();
        t.moveTo(x + dx * s, y + dy * s);
        t.lineTo(x - dy * s, y + dx * s);
        t.lineTo(x + dy * s, y - dx * s);
        t.close();
        c.drawPath(t, fill);
    }
}
