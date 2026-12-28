package com.hanoiselfnav.app;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import androidx.core.widget.NestedScrollView;

import com.google.android.material.bottomsheet.BottomSheetBehavior;
import com.google.android.material.bottomsheet.BottomSheetDialog;

import java.util.function.IntConsumer;

/** The few building blocks the screens and panels share. */
final class Ui {
    private final Context context;

    Ui(Context context) { this.context = context; }

    int dp(float v) { return Math.round(v * context.getResources().getDisplayMetrics().density); }

    ColorStateList colour(int id) { return context.getColorStateList(id); }

    TextView text(CharSequence s, int size, int colour, boolean bold) {
        TextView t = new TextView(context);
        t.setText(s);
        t.setTextSize(size);
        t.setTextColor(colour(colour));
        if (bold) t.setTypeface(null, Typeface.BOLD);
        return t;
    }

    TextView number(CharSequence s, int size) {
        TextView t = text(s, size, R.color.ink, false);
        t.setTypeface(Typeface.create("sans-serif-condensed", Typeface.BOLD));
        return t;
    }

    ImageView icon(int id, int colour, int size) {
        ImageView v = new ImageView(context);
        v.setImageResource(id);
        v.setImageTintList(colour(colour));
        v.setLayoutParams(new LinearLayout.LayoutParams(dp(size), dp(size)));
        v.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        return v;
    }

    Drawable drawable(int id, int size) {
        Drawable d = context.getDrawable(id).mutate();
        d.setBounds(0, 0, dp(size), dp(size));
        return d;
    }

    /** Lets a view show that it was touched. */
    <V extends View> V tap(V v, View.OnClickListener click) {
        TypedValue ripple = new TypedValue();
        context.getTheme().resolveAttribute(android.R.attr.selectableItemBackground, ripple, true);
        v.setForeground(context.getDrawable(ripple.resourceId));
        v.setClipToOutline(true);
        if (click != null) v.setOnClickListener(click);
        return v;
    }

    /** A picture and some words in a small rounded box. */
    TextView label(int icon, CharSequence s, int size, int back, int ink, int height) {
        TextView t = text(s, size, ink, false);
        t.setGravity(Gravity.CENTER_VERTICAL);
        t.setBackgroundResource(back);
        t.setPadding(dp(icon == 0 ? 13 : 10), 0, dp(12), 0);
        if (icon != 0) {
            t.setCompoundDrawablesRelative(drawable(icon, size + 4), null, null, null);
            t.setCompoundDrawablePadding(dp(7));
        }
        t.setLayoutParams(space(ViewGroup.LayoutParams.WRAP_CONTENT, dp(height), 8, 0));
        return t;
    }

    LinearLayout.LayoutParams space(int width, int height, int end, int top) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(width, height);
        p.setMarginEnd(dp(end));
        p.topMargin = dp(top);
        return p;
    }

    <V extends View> V below(V v, int above) {
        v.setLayoutParams(space(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT, 0, above));
        return v;
    }

    LinearLayout row() {
        LinearLayout r = new LinearLayout(context);
        r.setGravity(Gravity.CENTER_VERTICAL);
        return r;
    }

    LinearLayout column() {
        LinearLayout c = new LinearLayout(context);
        c.setOrientation(LinearLayout.VERTICAL);
        return c;
    }

    /** Takes what is left of a row. */
    <V extends View> V wide(V v) {
        v.setLayoutParams(new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        return v;
    }

    /** A picture at the start, words beside it. */
    LinearLayout line(int icon, int colour, View words, int height) {
        LinearLayout r = row();
        r.setMinimumHeight(dp(height));
        ImageView i = icon(icon, colour, 24);
        ((LinearLayout.LayoutParams) i.getLayoutParams()).setMarginEnd(dp(14));
        r.addView(i);
        r.addView(wide(words));
        return r;
    }

    /** Equal choices side by side, one of them chosen. */
    LinearLayout segments(int[] icons, String[] names, int chosen, IntConsumer pick) {
        LinearLayout r = row();
        r.setBackgroundResource(R.drawable.field);
        r.setPadding(dp(4), dp(4), dp(4), dp(4));
        for (int i = 0; i < names.length; i++) {
            int k = i;
            LinearLayout box = row();
            box.setGravity(Gravity.CENTER);
            box.setBackgroundResource(R.drawable.segment);
            if (icons != null) {
                ImageView d = icon(icons[i], R.color.on_plate_ink, 20);
                ((LinearLayout.LayoutParams) d.getLayoutParams()).setMarginEnd(dp(7));
                box.addView(d);
            }
            box.addView(text(names[i], 15, R.color.on_plate_ink, false));
            box.setSelected(i == chosen);
            tap(box, v -> {
                for (int j = 0; j < r.getChildCount(); j++) r.getChildAt(j).setSelected(j == k);
                pick.accept(k);
            });
            r.addView(box, new LinearLayout.LayoutParams(0, dp(44), 1));
        }
        return r;
    }

    TextView button(int icon, String s, View.OnClickListener click) {
        TextView t = label(icon, s, 16, R.drawable.field, R.color.ink, 52);
        t.setTypeface(null, Typeface.BOLD);
        t.setPadding(dp(16), 0, dp(16), 0);
        return tap(t, click);
    }

    /** A panel from the bottom with a title and a cross. Add the rest to its box, then call show(). */
    static final class Sheet extends BottomSheetDialog {
        final LinearLayout box;
        private final NestedScrollView scroll;
        private final Ui ui;

        Sheet(Context c, CharSequence title) {
            super(c);
            ui = new Ui(c);
            LinearLayout all = ui.column();
            LinearLayout head = ui.row();
            head.setPadding(ui.dp(18), ui.dp(10), ui.dp(6), ui.dp(4));
            TextView t = ui.text(title, 21, R.color.ink, true);
            t.setMaxLines(2);
            head.addView(ui.wide(t));
            ImageView close = ui.icon(R.drawable.ic_close, R.color.ink, 48);
            close.setPadding(ui.dp(12), ui.dp(12), ui.dp(12), ui.dp(12));
            close.setContentDescription("Đóng");
            close.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_YES);
            head.addView(ui.tap(close, v -> dismiss()));
            box = ui.column();
            box.setPadding(ui.dp(18), 0, ui.dp(18), ui.dp(20));
            scroll = new NestedScrollView(c);
            scroll.addView(box);
            all.addView(head);
            all.addView(scroll);
            setContentView(all);
            getBehavior().setState(BottomSheetBehavior.STATE_EXPANDED);
            getBehavior().setSkipCollapsed(true);
            ((View) all.getParent()).setBackgroundResource(R.drawable.sheet);
        }

        /** Leaves the upper part of the map in sight, so that changes to it can be seen. */
        void low() {
            scroll.getLayoutParams().height = Math.round(scroll.getResources().getDisplayMetrics().heightPixels * 0.55f);
            if (getWindow() != null) getWindow().setDimAmount(0);
        }
    }

    /** A list to pick one thing from. */
    void menu(CharSequence title, int[] icons, String[] names, IntConsumer pick) {
        Sheet s = new Sheet(context, title);
        for (int i = 0; i < names.length; i++) {
            int k = i;
            s.box.addView(tap(line(icons[i], R.color.accent, text(names[i], 16, R.color.ink, false), 52), v -> {
                s.dismiss();
                pick.accept(k);
            }));
        }
        s.show();
    }
}
