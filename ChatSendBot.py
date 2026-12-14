#モジュールのインポート
from typing import Literal
import discord
import asyncio
from dataclasses import dataclass
import os
from dotenv import load_dotenv
from pydantic import BaseModel

load_dotenv()
token_key = os.getenv("TOKEN_KEY")
#Clientのインスタンスを作成
intents = discord.Intents.default()
intents.message_content = True
client = discord.Client(intents=intents)

text_channel_permitted = ("一般")
vc_channel_permitted = ("一般")
account_linked_users = ("user1", "user2", "user3")  # 連携済みのユーザー名を保持するタプル

#アカウント連携判定関数
def is_linked_account(user):
    if user.name in account_linked_users:
        return True
    else:
        return False

# Bot起動時に呼び出される関数
@client.event
async def on_ready():
    print("Ready!")

@dataclass(kw_only=True)
class Message(BaseModel):
    """
    Discordの任意のチャンネルのチャットを変形して送信する
    """

    """
    input形式：
    user_name: str  # ユーザーの名前
    content: str  # コンテンツ 将来は画像データとかも入る
    type: Literal["text", "image", "video", "sound", "file"]  # コンテンツのデータがテキストか画像かなどを指定
    authority:Literal["private","public","stream"] #権限設定
    detail:Optional[int|str]=None #publicの場合はdiscordの鯖名とかのより細かい権限について、streamまたはprivateの場合は未定(今後のために残す)
    """

    def __init__(self, name: str, content: str, Type: Literal["text", "image", "video", "sound", "file"], authority: Literal["private", "public", "stream"]):
        self.user_name = name
        self.content = content
        self.type = Type
        self.authority = "public"
        self.detail = "discord:" + discord.Client.guild.name

    # メッセージ受信時に呼び出される関数
    @client.event
    async def on_message(self, message):
        # 自身が送信したメッセージには反応しない
        if message.author.bot:
            return

        # ユーザからのメッセージが"/link"の場合に反応
        if message.content == "/link":
            if is_linked_account(message.author):
                await message.reply("アカウントが連携されています。")
            else:
                await message.reply("アカウント連携はこちらから行えます: https://commentsite.vercel.app")

        # ユーザからのメッセージが"/allow"の場合に反応       
        if message.content == "/allow":
            await message.reply("送信可能なテキストチャンネル・vcチャンネルは以下の通りです:\n" + "\n".join(text_channel_permitted) + "\n".join(vc_channel_permitted))

        # ユーザからのメッセージが"/deny"の場合に反応
        if message.content == "/deny":
            await message.reply("送信が禁止されているテキストチャンネル・vcチャンネルは以下の通りです:\n" + "\n".join(text_channel_permitted) + "\n".join(vc_channel_permitted))

# Bot起動
client.run(token_key)
