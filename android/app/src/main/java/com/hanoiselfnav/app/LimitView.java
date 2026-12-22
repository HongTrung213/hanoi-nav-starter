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
    private boolean posted, over;

    public LimitView(Context c, AttributeSet a) {
        super(c, a);
        p.setTextAlign(Paint.Align.CENTER);
        p.setTypeface(Typeface.DEFAULT_BOLD);
    }

    void show(int limit, boolean posted, boolean over) {
        this.limit = limit;
        this.posted = posted;
        this.over = over;
        setContentDescription((posted ? "Biển tốc độ tối đa " : "Tốc độ tối đa theo luật ") + limit);
        setVisibility(limit > 0 ? VISIBLE : INVISIBLE);
        invalidate();
    }

    @Override
    protected void onDraw(Canvas c) {
        float r = Math.min(getWidth(), getHeight()) / 2f, x = getWidth() / 2f, y = getHeight() / 2f;
        p.setColor(posted ? 0xFFD92D20 : 0xFF8A94A3);
        c.drawCircle(x, y, r, p);
        p.setColor(over ? 0xFFD92D20 : Color.WHITE);
        c.drawCircle(x, y, r * 0.8f, p);
        p.setColor(over ? Color.WHITE : 0xFF101418);
        p.setTextSize(r * 0.85f);
        c.drawText(String.valueOf(limit), x, y + r * 0.3f, p);
    }
}
