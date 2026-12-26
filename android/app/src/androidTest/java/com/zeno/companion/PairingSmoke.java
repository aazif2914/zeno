package com.zeno.companion;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Intent;
import android.os.Bundle;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;

/** Emulator-only companion test APK. Pass a disposable link in the pairing argument. */
public class PairingSmoke extends Instrumentation {
    private String pairing;
    private EditText input;
    private Button pair, call;
    private boolean inbox, reminder;
    private String error = "";
    @Override public void onCreate(Bundle args) {
        super.onCreate(args);
        pairing = args.getString("pairing");
        start();
    }
    private void visit(View view) {
        if (view instanceof EditText && input == null) input = (EditText)view;
        if (view instanceof TextView) {
            String label = ((TextView)view).getText().toString();
            if ("Pair with PC".equals(label)) pair = (Button)view;
            if ("Answer Zeno".equals(label)) call = (Button)view;
            if ("Review request".equals(label)) inbox = true;
            if ("Check test results".equals(label)) reminder = true;
            if (label.startsWith("Disconnected") || label.startsWith("Scan a fresh")) error = label;
        }
        if (view instanceof ViewGroup) {
            ViewGroup group = (ViewGroup)view;
            for (int i=0; i<group.getChildCount(); i++) visit(group.getChildAt(i));
        }
    }
    @Override public void onStart() {
        Bundle result = new Bundle();
        if (pairing == null || !pairing.startsWith("wss://")) { finish(0,result); return; }
        Intent intent = new Intent(Intent.ACTION_MAIN).setClassName(getTargetContext(), "com.zeno.companion.MainActivity")
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK);
        Activity a = startActivitySync(intent);
        runOnMainSync(() -> {
            visit(a.getWindow().getDecorView());
            input.setText(pairing);
            pair.performClick();
        });
        for (int i=0; i<40; i++) {
            android.os.SystemClock.sleep(1000);
            runOnMainSync(() -> visit(a.getWindow().getDecorView()));
            if (inbox && call != null && reminder) break;
        }
        result.putString("result", "review=" + inbox + " reminder=" + reminder + " ring=" + (call!=null) + " " + error);
        if (call != null) runOnMainSync(() -> call.performClick());
        android.os.SystemClock.sleep(70000);
        finish(inbox && call!=null && reminder ? Activity.RESULT_OK : 0,result);
    }
}
