package com.synthia.chat;

import android.app.Activity;
import android.graphics.Color;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private EditText endpointInput;
    private EditText modelInput;
    private EditText tokenInput;
    private EditText promptInput;
    private TextView responseView;
    private Button sendButton;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(24, 24, 24, 24);

        ScrollView scroll = new ScrollView(this);
        scroll.addView(content);

        TextView title = new TextView(this);
        title.setText("Synthia Chat");
        title.setTextSize(24);
        title.setTextColor(Color.BLACK);
        content.addView(title);

        TextView notice = new TextView(this);
        notice.setText(
                "Prompts are sent only when you tap Send. Use a trusted private-LAN model endpoint.");
        notice.setPadding(0, 8, 0, 16);
        content.addView(notice);

        endpointInput = addField(
                content,
                "Private IPv4 endpoint",
                "http://192.168.1.30:11434",
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        modelInput = addField(
                content,
                "Model",
                "synthia-siq-xyz:gemma3-1b",
                InputType.TYPE_CLASS_TEXT);
        tokenInput = addField(
                content,
                "Bearer token (optional; not saved)",
                "",
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        promptInput = addField(
                content,
                "Prompt",
                "",
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
        promptInput.setMinLines(4);
        promptInput.setGravity(Gravity.TOP | Gravity.START);

        sendButton = new Button(this);
        sendButton.setText("Send");
        content.addView(sendButton);

        responseView = new TextView(this);
        responseView.setTextIsSelectable(true);
        responseView.setPadding(0, 16, 0, 16);
        content.addView(responseView);

        setContentView(scroll);
        sendButton.setOnClickListener(this::sendPrompt);
    }

    private EditText addField(
            LinearLayout parent,
            String label,
            String hint,
            int inputType) {
        TextView labelView = new TextView(this);
        labelView.setText(label);
        labelView.setPadding(0, 8, 0, 4);
        parent.addView(labelView);

        EditText field = new EditText(this);
        field.setSingleLine(!"Prompt".equals(label));
        field.setHint(hint);
        field.setInputType(inputType);
        parent.addView(field);
        return field;
    }

    private void sendPrompt(View ignored) {
        final URI endpoint;
        final String model = modelInput.getText().toString().trim();
        final String prompt = promptInput.getText().toString().trim();
        final String token = tokenInput.getText().toString();
        try {
            endpoint = validateEndpoint(endpointInput.getText().toString());
            if (model.isEmpty() || prompt.isEmpty()) {
                throw new IllegalArgumentException("Enter a model and prompt.");
            }
        } catch (IllegalArgumentException error) {
            responseView.setText(error.getMessage());
            return;
        }

        sendButton.setEnabled(false);
        responseView.setText("Waiting for the local model...");
        executor.execute(() -> {
            String result;
            try {
                result = requestModel(endpoint, model, prompt, token);
            } catch (IOException | JSONException | IllegalArgumentException error) {
                result = "Request failed: " + error.getMessage();
            }
            final String displayedResult = result;
            runOnUiThread(() -> {
                responseView.setText(displayedResult);
                sendButton.setEnabled(true);
            });
        });
    }

    private static URI validateEndpoint(String raw) {
        URI endpoint;
        try {
            endpoint = URI.create(raw.trim());
        } catch (IllegalArgumentException error) {
            throw new IllegalArgumentException("Enter a valid private IPv4 endpoint.");
        }
        String scheme = endpoint.getScheme();
        String host = endpoint.getHost();
        int port = endpoint.getPort();
        if (!("http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme))
                || host == null
                || endpoint.getUserInfo() != null
                || endpoint.getQuery() != null
                || endpoint.getFragment() != null
                || !(endpoint.getPath().isEmpty() || "/".equals(endpoint.getPath()))
                || (port != -1 && (port < 1 || port > 65535))
                || !isPrivateIpv4(host)) {
            throw new IllegalArgumentException(
                    "Use an HTTP(S) endpoint with a private IPv4 address and no path or credentials.");
        }
        return endpoint;
    }

    private static boolean isPrivateIpv4(String host) {
        String[] parts = host.split("\\.", -1);
        if (parts.length != 4) {
            return false;
        }
        int[] octets = new int[4];
        for (int i = 0; i < parts.length; i++) {
            if (!parts[i].matches("[0-9]{1,3}")) {
                return false;
            }
            octets[i] = Integer.parseInt(parts[i]);
            if (octets[i] > 255 || !Integer.toString(octets[i]).equals(parts[i])) {
                return false;
            }
        }
        return octets[0] == 10
                || (octets[0] == 172 && octets[1] >= 16 && octets[1] <= 31)
                || (octets[0] == 192 && octets[1] == 168);
    }

    private static String requestModel(
            URI endpoint,
            String model,
            String prompt,
            String token) throws IOException, JSONException {
        HttpURLConnection connection = null;
        try {
            URI api = endpoint.resolve("/api/generate");
            connection = (HttpURLConnection) api.toURL().openConnection();
            connection.setRequestMethod("POST");
            connection.setConnectTimeout(10_000);
            connection.setReadTimeout(120_000);
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type", "application/json");
            if (!token.isEmpty()) {
                connection.setRequestProperty("Authorization", "Bearer " + token);
            }

            JSONObject payload = new JSONObject();
            payload.put("model", model);
            payload.put("prompt", prompt);
            payload.put("stream", false);
            byte[] body = payload.toString().getBytes(StandardCharsets.UTF_8);
            try (OutputStream output = connection.getOutputStream()) {
                output.write(body);
            }

            int status = connection.getResponseCode();
            InputStream responseStream = status >= 200 && status < 300
                    ? connection.getInputStream()
                    : connection.getErrorStream();
            String responseBody = readStream(responseStream);
            if (status < 200 || status >= 300) {
                throw new IOException("HTTP " + status + ": " + responseBody);
            }
            String response = new JSONObject(responseBody).optString("response", "").trim();
            if (response.isEmpty()) {
                throw new IOException("The model returned an empty response.");
            }
            return response;
        } finally {
            if (connection != null) {
                connection.disconnect();
            }
        }
    }

    private static String readStream(InputStream stream) throws IOException {
        if (stream == null) {
            return "";
        }
        try (InputStream input = stream;
             ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[4096];
            int count;
            while ((count = input.read(buffer)) != -1) {
                if (output.size() + count > 1_048_576) {
                    throw new IOException("Model response exceeded the 1 MiB limit.");
                }
                output.write(buffer, 0, count);
            }
            return new String(output.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    @Override
    protected void onDestroy() {
        executor.shutdownNow();
        super.onDestroy();
    }
}
