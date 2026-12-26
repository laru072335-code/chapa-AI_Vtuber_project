"""
LLMにリクエストを投げるためのファイル
"""
import litellm
import asyncio
import re
import requests
from type_list import *
from database_utilities import Get_content,internet_access
import json
from utilties import get_app_dir
#from Tool import Tools

class LLMProvider():
    """
    LLMにリクエストを投げる基本形
    tool callingするとき、温度が高いと厄介かも
    """
    def __init__(self,setting:Settings):
        """
        ここでシステムプロンプトなどの初期設定の処理をする。
        ここでインターネットに繋がっているかの判定するための関数が欲しい
        """
        self.get_content=Get_content()
        self.AImodel=setting.ai_model
        

        with open(get_app_dir("system_prompt.md"),"r+",encoding="utf-8")as f:
            prompt=f.read()

        if internet_access():
            responce=requests.get(url=f"{setting.DB_API}/system_prompt")
            internet_prompt=responce.json()

            if internet_prompt!=prompt:
                with open(get_app_dir("system_prompt.md"), "w", encoding="utf-8") as f:
                    f.write(internet_prompt)
                    prompt = internet_prompt
                    print(f"システムプロンプトを更新しました")

        else:
            print("警告！！　システムプロンプトを取得できませんでした。ネットの接続を確認してください。")
            print("存在すれば、オフラインに保存されているシステムプロンプトを使用します。")

        self.prompt=prompt
        #ここはinput_typeから権限を決めるようにする
        #tool=Tools(setting)
        #self.TOOLS, self.AVAILABLE_FUNCTIONS=tool.tools()

    
    async def create_comment(self,in_q:asyncio.Queue[Message],voice_q:asyncio.Queue,*out_q:asyncio.Queue[Message]):
        """
        応答を生成するためのメソッド
        voice_qには句読点ごとに区切って、またout_qには回答を丸ごと入れる
        """
        profile={}
        while True:
            profile={}
            prompt = await in_q.get()
            self.profile=self.get_content.get_user_profile(prompt.authority)  
            if isinstance(self.profile,Profile):
                profile={
                    "profile_summary": self.profile.user_summary,
                    "last_updated": self.profile.last_updated
                }
            elif isinstance(self.profile,Stream_summary):
                profile={
                    "stream_name": self.profile.stream_name,
                    "summary": self.profile.stream_summary
                }
            else:
                print("プロフィールなどの事前情報を取得できませんでした。")
            comment_list=[
                {
                    "content":[
                    {"type":"text","text":self.prompt},
                    {"type":"text","text":json.dumps(profile, ensure_ascii=False)}# dictはjsonしてから渡す
                    ],
                    "role":"system"
                }
            ]
            
            comments=self.get_content.get_content(prompt.authority)

            for comment in comments:
                if comment.role=="user":
                    comment_list.append({"content":[
                    {"type":"text","text":comment.user_name},
                    {"type":"text","text":comment.text}
                    ],
                    "role":"user"})
                elif comment.role=="assistant":
                    comment_list.append({"content":[
                    {"type":"text","text":comment.text}
                    ],
                    "role":"assistant"})
                else:
                    raise ValueError(f"commentに想定されていないロール{comment.role}が入っています。")
            comment_list.append({"content":[
                {"type":"text","text":prompt.user_name},
                {"type":"text","text":prompt.content}
                ],
                "role":"user"})
            response=await litellm.acompletion(
                model=self.AImodel,
                messages=comment_list,
                tool_choice="auto",
                #tools=self.TOOLS,
                #stream=True
            )
            works=[]
            answer=response.choices[0].message.content
            answers =re.split(r"(?<=[、。？！\s])",answer)
            for q in out_q:
                works.append(asyncio.create_task(q.put(Message(user_name="assistant",content=answer,type=prompt.type,authority=prompt.authority,detail=prompt.detail))))
            for ans in answers:
                works.append(asyncio.create_task(voice_q.put(ans)))
            await asyncio.gather(*works)    
            


    def create_summary(self,prompts:list[Comment]):
        """
        クラスタ、配信、ユーザーの傾向などの要約作成のためのもの
        テキストのリストを渡す
        """
        message_list=[{"content":"Summarize the information provided below, and describe the subject of the conversation in 400 characters or less.","role":"system"}]
        for comment in prompts:
            if comment.role=="user":
                message_list.append({"content":[
                {"type":"text","text":comment.text}
                ],
                "role":"user"})
            elif comment.role=="assistant":
                message_list.append({"content":[
                {"type":"text","text":comment.text}
                ],
                "role":"assistant"})
            else:
                raise ValueError(f"commentに想定されていないロール{comment.role}が入っています。")
        response = litellm.completion(
                    model=self.AImodel, 
                    messages=message_list, 
                    #stream=True
                )
        return response.choices[0].message.content
