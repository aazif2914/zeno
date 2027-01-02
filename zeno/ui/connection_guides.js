'use strict';

const providerNames={gemini:'Google Gemini',openai:'OpenAI',claude:'Anthropic Claude',groq:'Groq',deepseek:'DeepSeek',openrouter:'OpenRouter',nvidia:'NVIDIA',opencode:'OpenCode',meta:'Meta / Instagram',custom:'Custom endpoint'};
const providerGuides = {
  gemini:['https://aistudio.google.com/apikey','Create a Gemini API key in Google AI Studio.'],
  openai:['https://platform.openai.com/api-keys','Create a project API key. Your API account needs available credit.'],
  claude:['https://console.anthropic.com/settings/keys','Create an Anthropic API key in the console.'],
  groq:['https://console.groq.com/keys','Create a Groq API key for your account.'],
  deepseek:['https://platform.deepseek.com/api_keys','Create a DeepSeek API key.'],
  openrouter:['https://openrouter.ai/settings/keys','Create a key and check which models your account can access.'],
  nvidia:['https://build.nvidia.com','Choose a model and use Get API Key.'],
  opencode:['https://opencode.ai/auth','Use an OpenCode API key here. Desktop sign-in is managed in OpenCode itself.'],
  custom:['https://platform.openai.com/docs/api-reference','Use your provider’s OpenAI-compatible base URL, model ID, and key.']
};

const SERVICE_GUIDES = {
  workspace:{
    about:'Check upcoming meetings, recent Drive files and open Tasks. Each needs its own permission.',
    link:['Google Cloud console','https://console.cloud.google.com/apis/dashboard'],
    steps:['Enable the Calendar, Drive or Tasks API in your Google Cloud project.',
           'Use your OAuth client to authorize the read scopes you need, such as calendar.readonly, drive.metadata.readonly or tasks.readonly.',
           'Save the OAuth access token below. Test access and check the permissions listed for each service.'],
    note:'Tokens can expire. Replace an expired token here. To create a reviewed draft, grant gmail.compose and type “draft email to address | subject | message”. Drafts are saved locally for approval. Zeno does not send them.',
    fields:[['token','OAuth access token','password']]
  },
  discord:{
    about:'Chat with Zeno by direct message from your approved Discord account.',
    link:['Discord Developer Portal','https://discord.com/developers/applications'],
    steps:['Create an application. Open Bot and copy its bot token.',
           'Install the bot on a private server you manage. In Discord, enable Developer Mode under User Settings → Advanced, then copy your own User ID.',
           'Save both values and test the token. Choose Start bot, wait for it to come online, then send the bot a direct message.'],
    note:'The bot answers direct messages only from the user IDs you allow. It runs while Zeno is open.',
    fields:[['token','Bot token','password'],['owner_ids','Allowed Discord user IDs','text','Separate multiple IDs with commas.']]
  },
  instagram:{
    about:'Read your professional account profile and media. Publishing still requires approval.',
    link:['Meta Graph API Explorer','https://developers.facebook.com/tools/explorer/'],
    steps:['Link an Instagram Business or Creator account to a Facebook Page you manage. Use a Meta app set up for Instagram API with Facebook Login.',
           'In Graph API Explorer, select that app. Generate a user token with instagram_basic and the Page permissions your app needs. For publishing, request instagram_content_publish.',
           'In Explorer, run /me/accounts?fields=name,instagram_business_account{id,username}. Copy the numeric ID inside instagram_business_account, then save and test.'],
    note:'The test reads your profile. Try “Show Instagram comments” or “Show Instagram conversations” to check their permissions separately. Conversations show participants and dates only.',
    fields:[['token','Meta access token','password'],['ig_user_id','Instagram account ID','text','Use the Instagram ID, not the Facebook Page ID or @handle.']]
  },
  spotify:{
    about:'Search Spotify from Zeno. Playback uses a user token with playback permissions.',
    link:['Spotify Developer Dashboard','https://developer.spotify.com/dashboard'],
    steps:['Create a Spotify app and copy its client ID and secret for catalog search. For playback, also add a user access token with the required scopes.','Save your credentials, then run Test connection.'],
    fields:[['client_id','Client ID','text'],['client_secret','Client secret','password'],['access_token','User access token','password','Optional for catalog search.']]
  },
  smart_home:{
    about:'See supported Home Assistant devices and request device actions through Zeno.',
    note:'Try “Turn off Desk in Home Assistant” with the exact name of a light, switch or fan. Review the device and action in Approvals within 15 minutes.',
    steps:['Open your Home Assistant profile and create a long-lived access token.','Enter the address you use to open Home Assistant and paste the token.'],
    fields:[['base_url','Home Assistant address','url','For example, http://homeassistant.local:8123'],['token','Long-lived access token','password']]
  },
  gmail:{
    link:['Google app passwords','https://myaccount.google.com/apppasswords'],
    about:'Read recent inbox headers through Gmail’s IMAP connection.',
    note:'Try “What needs my attention?” for an unread count and updates from your other connected apps. “Quiet Gmail alerts at night” mutes popups between 10 PM and 8 AM.',
    steps:['In your Google account, create an app password if your account supports it.','Enter your Gmail address and the app password.'],
    fields:[['username','Gmail address','email'],['password','Google app password','password']]
  },
  broker:{
    about:'Check access to the Alpaca account selected in Zeno’s configuration.',
    steps:['Create paper trading keys in the Alpaca dashboard. Zeno accepts paper accounts only.','Save the keys, then test account read access.'],
    fields:[['api_key_id','API key ID','password'],['api_secret_key','API secret key','password']]
  },
  woocommerce:{
    about:'Connect your store so Zeno can check products and orders.',
    note:'With Gmail connected, “Find emails for order 17” searches your mailbox for the order’s billing address. “Mark order 17 as completed” requires write access and your review. Replace 17 with your order ID.',
    steps:['In WordPress, open WooCommerce → Settings → Advanced → REST API and create a read-only key.','Enter the store address and both values from WooCommerce.'],
    fields:[['site_url','Store address','url','Use the root of the store, such as https://shop.example.com.'],['consumer_key','Consumer key','password'],['consumer_secret','Consumer secret','password']]
  },
  tuya:{
    about:'Connect compatible Tuya devices directly over your local network.',
    note:'Try “Turn on Desk with Tuya” using your configured device name. Review the exact target in Approvals. Some models only acknowledge the request.',
    steps:['Install the optional tinytuya package in the Python environment running Zeno.','Add each device’s id, ip, and key to smarthome.tuya_devices in config/config.json. Then test the connection.']
  },
  android:{
    link:['Android platform-tools','https://developer.android.com/tools/releases/platform-tools'],
    about:'USB debugging is an optional Android connection. For wireless chat, use Devices → Add device.',
    steps:['Install Android platform-tools on the laptop. Enable USB debugging under Developer options on the phone.','Connect with a data cable. Unlock the phone, accept the debugging prompt, then test.']
  }
};
