<!-- guide: google; version: 1; language: en -->
<!-- Fixed text, not written by the model. Jarvis sends one step at a time and waits for "done".
     {loopback_redirect}, {remote_redirect} and {settings_path} are filled in by core
     (jarvis/connect.py) from the same constants the daemon's sign-in uses. -->

## 1. Choose a Google Cloud project

Open https://console.cloud.google.com/projectcreate and create a project (any name, for example "snowpea"), or pick one you already have from the project list at the top of the console. This project owns the OAuth client that lets snowpea read your mail and calendar.

## 2. Turn on the Gmail MCP API and the Calendar MCP API

Google's Gmail and Calendar MCP servers are a Developer Preview. In your project, enable both APIs:

- Gmail MCP API: https://console.cloud.google.com/apis/library/gmailmcp.googleapis.com
- Calendar MCP API: https://console.cloud.google.com/apis/library/calendarmcp.googleapis.com

If a link does not open the API page, search the API library for "Gmail MCP" and "Calendar MCP". Google's own setup page is https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server.

## 3. Set up the OAuth consent screen

Open https://console.cloud.google.com/apis/credentials/consent. Choose "External" (or "Internal" if your Google account belongs to a Workspace organisation and only your organisation will use it), fill in the app name and your email, and add your own Google account as a test user. You do not need to publish the app.

While the app is in "Testing", Google may sign you out again after about a week. If that happens, only the sign-in in step 5 has to be repeated.

## 4. Create the OAuth client

Open https://console.cloud.google.com/apis/credentials, choose "Create credentials", then "OAuth client ID". Use these settings:

- Application type: **Desktop app**. Do not pick "Web application".
- Mark the client for use by an AI-powered agent, as Google's setup page above describes.
- Do not add any redirect URI. A Desktop app client accepts snowpea's redirect on its own.

The redirect snowpea uses when you sign in on your PC (the snowpea desktop app, the terminal app, or snowpea web opened on the PC itself) is `{loopback_redirect}`. The port is a free one that your computer picks each time you press Connect, which is why Google's Desktop app type is the right one: it accepts any port on 127.0.0.1.

If you open snowpea web from a different computer, the web page normally asks for `{remote_redirect}` on the address you opened it at instead. A Desktop app client does not accept that address, and a remote web login cannot finish this sign-in anyway. Do the connect on the PC where snowpea runs.

When Google shows the client ID and the client secret, keep that window open. Do not copy them into this chat.

## 5. Enter the client ID and secret on your PC

This step has to be done at your PC. Open **{settings_path}** in the snowpea app. Paste the client ID and the client secret there, then press Connect. snowpea saves the secret in its own credential store, adds the Gmail and Calendar servers, and opens Google's sign-in in your browser. Sign in with the account you added as a test user and allow the access Google lists.

Never type the client ID or the client secret into a chat. If you paste one here by mistake, snowpea removes it before I see it and before it is saved in this conversation. Copies can still exist where you typed it: the chat history of Telegram or Discord, the app's input box, your clipboard. Delete them there, and if the secret was ever shown outside the settings window, create a new one in Google.

## 6. Check that it worked

Tell me when you are done and I will check the sign-in. I will report which of Gmail and Calendar are signed in. Google's sign-in does not tell snowpea the account name, so I will not name one. Reading mail and the calendar then runs without asking; drafting, labelling and every calendar change still ask you first.
