# Connect ShortsFactory to your YouTube channel

You do this once. Google changes these pages now and then, so a button may be named a little differently.

**Use the Google account your channel is on for every step.**

## 1. Get the file from Google

1. Open [Google's page for apps only you use](https://console.cloud.google.com/auth/overview/personal) and sign in.
2. Under the project, choose **Create a new project**. Any name works, such as *ShortsFactory*.
3. For the application type, choose **Desktop app**.
4. Leave the box about an AI agent empty.
5. Read Google's terms, tick the box if you agree, and click **Continue**.
6. A box says the client was created. Click **Download JSON** before you close it. Google only shows it once.

Keep that file private, like a password. Don't email it or paste it into a chat.

## 2. Switch YouTube on

1. Open [YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com).
2. At the top of the page, check that the project you just made is the one chosen.
3. Click **Enable**. It can take a few minutes to start working.

## 3. Connect

1. In ShortsFactory, open **Ready to post**, click **Upload to YouTube**, then **Connect YouTube**.
2. Pick the file you downloaded. Its name starts with *client_secret*.
3. Your browser opens. Choose the account your channel is on and allow both things it asks for.
4. Go back to ShortsFactory. It should say **Goes to** and your channel's name.

## 4. Try one video

1. Leave **Publish them on a schedule** off and upload one video. It goes up private.
2. Look at it in YouTube Studio. Delete it there if you don't want it.

## If it doesn't work

- **"client_user_mismatch", or your channel isn't found.** Your channel may be a brand account, which this kind of project may not allow. Make another project at [Google Auth Platform](https://console.cloud.google.com/auth/overview): click **Get started**, choose **External**, then under **Audience** click **Publish app**, and under **Clients** create a **Desktop app** and download its file. Do step 2 again for that project. Google will then warn that it hasn't checked the app. That is expected, because the app is your own.
- **"YouTube isn't switched on for your Google project yet."** Do step 2, wait five minutes and try again.
- **You lost the file.** Make a new project and start again. The old one does no harm.
