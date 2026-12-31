# Gmail warnings

Granary signs in to Gmail with Google's own sign-in page. It never sees your password, and it only gets permission to **send** mail, not read it.

Some products, such as TrueNAS, have one Google app shared by all their users. Granary has no company or server behind it, so you make your own free one. It takes about 10 minutes, once. Google moves these pages around, so names may differ slightly.

## 1. Make a Google client

1. Open [console.cloud.google.com](https://console.cloud.google.com) and create a project called `Granary`.
2. Search for **Gmail API**, open it, and press **Enable**.
3. Open **Google Auth Platform** and press **Get started**. Enter the app name `Granary` and your email, and choose **External**.
4. Under **Audience**, press **Publish app**. If you leave it in "Testing", Google ends the sign-in after 7 days and warnings stop. You don't need to submit it for verification for your own use.
5. Under **Clients**, press **Create client**, choose **Desktop app**, and create it. Copy the **client ID** and **client secret**.

## 2. Connect

1. In Granary, open **Settings**. Under **Gmail**, paste the client ID and secret, enter the address to send warnings to, and press **Connect Gmail**.
2. Google warns that it hasn't verified the app. That's expected, because the app is yours. Choose **Advanced**, then **Go to Granary**, and allow it to send email.
3. If you're on the same computer Granary runs on, you're done. On any other device, the browser ends on a **page that won't load**. That's expected: copy the whole address of that page, paste it into Granary, and press **Finish**.
4. Press **Send a test**.

## If warnings stop

Granary shows a message on the front page when it can't send. Google ends the sign-in if you change your Google password, remove Granary's access, or don't use it for six months. Press **Disconnect**, then connect again.
