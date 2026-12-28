package com.hanoiselfnav.app;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.util.AttributeSet;
import android.view.View;

/** Round speed-limit sign. Red ring for a mapped sign, grey ring for the legal default. */
public final class LimitView extends View {
    private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
    private int limit;
    private boolean posted;

    public LimitView(Context c, AttributeSet a) {
        super(c, a);
        p.setTextAlign(Paint.Align.CENTER);
        p.setTypeface(Typeface.create("sans-serif-condensed", Typeface.BOLD));
    }

    void show(int limit, boolean posted) {
        this.limit = limit;
        this.posted = posted;
        setContentDescription((posted ? "Biển tốc độ tối đa " : "Tốc độ tối đa theo luật ") + limit);
        setVisibility(limit > 0 ? VISIBLE : GONE);
        invalidate();
    }

    @Override
    protected void onDraw(Canvas c) {
        float r = Math.min(getWidth(), getHeight()) / 2f, x = getWidth() / 2f, y = getHeight() / 2f;
        p.setColor(Color.WHITE);  // a thin white edge, so the red ring stands out on the red "too fast" box
        c.drawCircle(x, y, r, p);
        p.setColor(posted ? 0xFFD32019 : 0xFF7C8796);
        c.drawCircle(x, y, r * 0.94f, p);
        p.setColor(Color.WHITE);
        c.drawCircle(x, y, r * 0.71f, p);
        p.setColor(0xFF101418);
        p.setTextSize(r * (limit > 99 ? 0.72f : 0.92f));
        c.drawText(String.valueOf(limit), x, y + p.getTextSize() * 0.355f, p);
    }
}
