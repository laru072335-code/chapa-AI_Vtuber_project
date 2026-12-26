"""
データベースアクセスの基礎部分
"""
from abc import ABC, abstractmethod
import numpy as np
import json
from type_list import *
import sqlite3
from supabase import create_client, Client
from datetime import datetime,timezone
from typing import Literal
import os
import requests 
from public_database_login import login
import keyring
import threading
import jwt
from utilties import get_app_dir

class DatabaseError(Exception):
    pass

def get_username():
    """
    コメントログを返すときに必要
    """
    with open(get_app_dir("userprofile.json"),"r+",encoding="UTF-8")as f:
        data=json.load(f)
        return data["username"]

def vector_to_float_list(vector)->list[float]:
    """
    DB/APIごとに異なるベクトル表現を list[float] に正規化する
    - bytes/bytearray/memoryview: sqliteにfloat32のBLOBで保存したもの
    - str: APIが返すJSON文字列(例:"[0.1, 0.2]")
    - list/tuple/np.ndarray: そのままfloatのリストへ
    """
    if vector is None:
        return []
    if isinstance(vector,(bytes,bytearray,memoryview)):
        return np.frombuffer(bytes(vector),dtype=np.float32).tolist()
    if isinstance(vector,str):
        vector=json.loads(vector)
    return [float(v) for v in vector]

class database(ABC):
    """
    データベースにアクセスする時の基本形
    エラーの場合はDataBaseErrorを返す。
    """
    @abstractmethod
    def __init__(self):
        pass

    @abstractmethod
    def conversation_save(self,user_name:str,text:str,vector:list[float],authority:Literal["private","public","stream"],detail:str):
        """
        会話内容を保存する
        """

    @abstractmethod
    def get_comment(self,mode:str)->list[Comment]:
        """
        クラスタリングまたは、短期記憶に使用するログを取得する\n
        modeは、要約のためのコメント取得なのか、短期記憶(ログ)のためのものなのか指定する
        - summaryと入力すると、要約用(DBのis_clusteredタグをTrueにする)
        - logと入力すると、短期記憶(ログ)用(直近30件)
        Comment.vectorは保存形式(bytes/JSON文字列)によらず常にlist[float]で返す
        """
        pass

    @abstractmethod
    def memory_update(self):
        """
        クラスタリングした結果をデータベースに反映する
        """
        pass

    @abstractmethod
    def search(self,word,vec):
        """
        LLMが検索する時用
        streamには存在しない
        """
        pass

    @abstractmethod
    def get_profile(self)->Profile:
        """
        ユーザーのプロフィールを返す関数
        streamの場合は前回の配信の要約を返す。
        """
        pass

    @abstractmethod
    def get_topic(self)->list[Topic]:
        """
        最近の会話トピックを返す関数
        streamには存在しない
        """
        pass

class stream_database(database):
    """
    配信側用のデータ保存
    """
    def __init__(self,stream_id:int):
        self.stream_id=stream_id
        self.supabase: Client = create_client(
        os.environ.get("SUPABASE_URL"),
        os.environ.get("SUPABASE_KEY")
        )

    def _name_to_id(self,username:str):
        responce=self.supabase.table('user_profile').select('user_id').eq('user_name',username).execute()
        if responce.data==[]:
            print("警告!!そのユーザーはユーザー登録していません。")
            return None
        return responce.data[0]['user_id']

    def _id_to_name(self,userid:int):
            responce=self.supabase.table('user_profile').select('user_name').eq('user_id',userid).execute()
            if responce.data==[]:
                print("警告!!そのユーザーはユーザー登録していません。")
                return None
            return responce.data[0]['user_name']

    def conversation_save(self, user_name:str,text:str, vector:list[float], authority:Literal["private","public","stream"],detail:int,is_assistant:bool=False):
        user_id=self._name_to_id(user_name)
        if is_assistant:
            data={
                    "user_id":0,
                    "text":text,
                    "vector":vector,
                    "authority":authority,
                    "detail":detail
                }
            self.supabase.table('interest_records').insert(data).execute()
        
        elif user_id:
            data={
                "user_id":user_id,
                "text":text,
                "vector":vector,
                "authority":authority,
                "detail":detail
            }
            self.supabase.table('interest_records').insert(data).execute()
        else:
            print("警告！！ この内容は保存されません。")

    def get_comment(self,mode:str)->list[Comment]:

        return_list=[]
        if mode=="summary":
            response=self.supabase.table('interest_records').select("record_id,user_id,text,vector,timestamp").eq('detail',self.stream_id).execute()
            self.supabase.table('interest_records').update({"is_clustered":True}).eq('detail',self.stream_id).execute()
            data=response.data
           
            for element in data:
                if element["user_id"]==0:
                    return_list.append(Comment(
                        int(element["record_id"]),
                        None,
                        "assistant",
                        element["text"],
                        vector_to_float_list(element["vector"]),
                        datetime.fromisoformat(element["timestamp"])))
                else:
                    name=self._id_to_name(element["user_id"])
                    return_list.append(Comment(
                        int(element["record_id"]),
                        name,
                        "user",
                        element["text"],
                        vector_to_float_list(element["vector"]),
                        datetime.fromisoformat(element["timestamp"])))
                    
            return return_list
        
        elif mode=="log":
            response=self.supabase.table("interest_records").select("record_id,user_id,text,vector,timestamp").eq('detail',self.stream_id).order('timestamp', desc=True).limit(30).execute()

            for row in response.data:
                if row["user_id"]==0:
                    return_list.append(Comment(
                        int(row["record_id"]),
                        None,
                        "assistant",
                        row["text"],
                        vector_to_float_list(row["vector"]),
                        datetime.fromisoformat(row["timestamp"])))
                else:
                    name=self._id_to_name(row["user_id"])
                    return_list.append(Comment(
                        int(row["record_id"]),
                        name,
                        "user",
                        row["text"],
                        vector_to_float_list(row["vector"]),
                        datetime.fromisoformat(row["timestamp"])))
                    
            return return_list

        else:
            raise ValueError("modeに変な値が入っています。")

    def memory_update(self,stream_name:str,stream_summary:str,topic_data:list[Topic]):
        data={
                "stream_id":self.stream_id,
                "stream_name":stream_name,
                "summary":stream_summary
            }
        self.supabase.table('stream_summary').insert(data).execute()
        # topic_clusterもpostgrest内部のjson=を通るため、素のdict/listへ変換する
        data=[]
        for topic in topic_data:
            data.append({
                "topic":topic.topic,
                "vector":topic.vector,
                "record_id_list":topic.record_id_list
            })

        self.supabase.table('topic_cluster').insert(data).execute()

    def get_profile(self):
        """
        stremモードにおいては、前の配信の要約を取り出す。（前の配信はstream_idが今の配信から1を引いたものであると仮定する。）
        """
        try:
            responce=self.supabase.table("stream_summary").select("*").eq('detail',self.stream_id-1).execute()
            data=responce.data[0] # 一件しか引っかからないはず
            return Stream_summary(data["stream_name"],data["summary"],data["created_at"])
        except:
            print("警告！！　配信履歴が見つかりませんでした。Noneを返します。")
            return None

    def search(self):
        raise NotImplementedError

    def get_topic(self,stream_id):
        """
        今のところクラスタリングクラス以外で使う予定なし
        """
        responce=self.supabase.table('topic_history').select("topics,vector,created_at").eq("stream_id",stream_id).execute()
        data=responce.data
        return [Topic(element["topics"],vector_to_float_list(element["vector"]))for element in data]
        
class private_database(database):
    """
    プライベートな会話履歴などを保存するためのデータベース
    """
    def __init__(self,dbname:str):
        self._lock = threading.Lock()
        
        if not os.path.isfile(dbname):
            self.conn = sqlite3.connect(dbname, check_same_thread=False)
            self.create_table()
        else:
            self.conn = sqlite3.connect(dbname, check_same_thread=False)
    def _time_adjust(self,dt:datetime):
        """
        タイムゾーンを標準時にする
        """
        tz=timezone.utc
        if dt.tzinfo is None:
            return dt.replace(tzinfo=tz)
        return dt

    def create_table(self):
        """
        新しく保存用のファイルを作る
        そのファイルがすでにあるかの判定もする
        """
        with self._lock:
            cur=self.conn.cursor()
            cur.execute("""
            CREATE TABLE IF NOT EXISTS interest_records (
            record_id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            text TEXT NOT NULL,
            vector BLOB,
            is_clustered BOOL DEFAULT FALSE,
            is_assistant BOOL NOT NULL,
            detail TEXT);
                """)
            cur.execute("""
            CREATE TABLE IF NOT EXISTS topic_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            topic TEXT NOT NULL,
            vector BLOB NOT NULL,
            record_id_list BLOB NOT NULL,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP);
            """)
            self.conn.commit()
            _create_user_profile()

    def conversation_save(self,text:str,vector:list[float],is_assistant:bool,detail:str):
        vector_bytes = np.array(vector, dtype=np.float32).tobytes()
        with self._lock:
            cur=self.conn.cursor()
            cur.execute("INSERT INTO interest_records (text,vector,is_assistant,detail) VALUES (?,?,?,?)", (text, vector_bytes,is_assistant,detail))
            self.conn.commit()
    
    def memory_update(self,user_summary:str,topic_data:list[Topic]):
        with self._lock:
            cur=self.conn.cursor()
            cur.execute("UPDATE interest_records SET is_clustered = true WHERE is_clustered = false")
            with open(get_app_dir("userprofile.json"),"r+",encoding="UTF-8")as f:
                data=json.load(f)
                data["profile_summary"]=user_summary
                data["last_updated"]=datetime.now().isoformat()
                f.seek(0)
                json.dump(data,f)
                f.truncate()
            data = [(topics.topic, np.array(topics.vector, dtype=np.float32).tobytes(),np.array(topics.record_id_list,dtype=np.int64).tobytes())
                    for topics in topic_data]
            cur.executemany("INSERT INTO topic_history (topic, vector, record_id_list) VALUES (?, ?, ?)",data)
            self.conn.commit()

    def get_comment(self,mode:str)->list[Comment]:
        with self._lock:
            cur=self.conn.cursor()
            if mode=="summary":
                return_list=[]
                cur.execute(
                    "SELECT record_id,text, vector,is_assistant,timestamp FROM interest_records WHERE is_clustered = false")
                rows =cur.fetchall()
                for row in rows:
                    if row[3]:
                        date=datetime.fromisoformat(row[4])
                        return_list.append(Comment(
                            int(row[0]),
                            None,
                            "assistant",
                            row[1],
                            vector_to_float_list(row[2]),
                            self._time_adjust(date)))
                    else:
                        date=datetime.fromisoformat(row[4])
                        return_list.append(Comment(
                            int(row[0]),
                            get_username(),
                            "user",
                            row[1],
                            vector_to_float_list(row[2]),
                            self._time_adjust(date)))
                return return_list

            elif mode=="log":
                return_list=[]
                cur.execute(
                    "SELECT record_id,text, vector,is_assistant,timestamp FROM interest_records "
                    "ORDER BY timestamp DESC, record_id DESC LIMIT 30")
                rows =cur.fetchall()
                for row in rows:
                    #ここでタイムゾーンを標準時にする
                    if row[3]:
                        date=datetime.fromisoformat(row[4])
                        return_list.append(Comment(
                            int(row[0]),
                            None,
                            "assistant",
                            row[1],
                            vector_to_float_list(row[2]),
                            self._time_adjust(date)))
                    else:
                        date=datetime.fromisoformat(row[4])
                        return_list.append(Comment(
                            int(row[0]),
                            get_username(),
                            "user",
                            row[1],
                            vector_to_float_list(row[2]),
                            self._time_adjust(date)))

                return return_list
            else:
                raise ValueError("modeに変な値が入っています。")

    def get_profile(self)->Profile:
        with open(get_app_dir("userprofile.json"),"r",encoding="UTF-8")as f:
            data=json.load(f)
            return Profile(data["profile_summary"],data["last_updated"])

    def get_topic(self):
        with self._lock:
            cur=self.conn.cursor()
            cur.execute("SELECT topic,vector,created_at FROM topic_history")
            rows =cur.fetchall()
        return [Topic(row[0],vector_to_float_list(row[1]))for row in rows]
            

    def search(self):
        pass

class public_database(database):
    """
    パブリックな会話履歴などを保存するためのもの
    """
    def __init__(self,db_url:str,web_url:str):
        self.db_url=db_url
        self.web_url=web_url
        self.reply_id=None
        self.token=get_token(db_url,web_url)
        if not self.token:
            raise ValueError("tokenを取得できませんでした。")
        
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {self.token}"})

    def _post_request_preset(self,method:str,json):
        response=self.session.post(url=f"{self.db_url}/{method}",json=json)
        if response.status_code == 401:
            print("トークンが切れました。再取得を試みます...")
            self.token = get_token(self.db_url,self.web_url)
            self.session.headers.update({"Authorization": f"Bearer {self.token}"})
            response=self.session.post(url=f"{self.db_url}/{method}",json=json)
        return response
    
    def _get_request_preset(self,method:str):
        response=self.session.get(url=f"{self.db_url}/{method}")
        if response.status_code == 401:
            print("トークンが切れました。再取得を試みます...")
            self.token = get_token(self.db_url,self.web_url)
            self.session.headers.update({"Authorization": f"Bearer {self.token}"})
            response=self.session.get(url=f"{self.db_url}/{method}")
        return response


    def conversation_save(self,text:str,vector:list[float],authority:Literal["private","public","stream"],reply_id:int,detail:str):
        """
        会話内容を保存するがどれがどれに対する返信かわかるようにn番目に保存したことを返り値として返す。
        """
        #配信時はstream_idとreply_id両方があることからAIと判別する。
        if reply_id:
            responce=self._post_request_preset(
                        "conversation_save",
                        json={
                        "text": text,
                        "vector":vector ,
                        "authority": authority,
                        "reply_id":reply_id,
                        "detail":detail
                        })
            return None
        else:
            responce=self._post_request_preset(
                                "conversation_save",
                                json={
                                "text": text,
                                "vector":vector ,
                                "authority": authority,
                                "reply_id":None,
                                "detail":detail
                                })
            print(responce.json())
            return int(responce.json())
    
    def memory_update(self,user_summary:str,topic_data:list[Topic]):
        payload=[
            {"topic":t.topic,
             "vector":t.vector,
             "record_id_list":t.record_id_list
            } for t in topic_data]
        self._post_request_preset("user_topic_save",json=payload)
        self._post_request_preset("user_profile_update",json={"profile_summary":user_summary})
    
    def get_comment(self,mode:str)->list[Comment]:
        if mode=="summary":
            responce=self._get_request_preset("user_comments/summary")
            return_json=responce.json()
            return_list=[]
            for data in return_json:
                if data["is_assistant"]:
                    return_list.append(Comment(
                        int(data["record_id"]),
                        None,
                        "assistant",
                        data["text"],
                        vector_to_float_list(data["vector"]),
                        datetime.fromisoformat(data["timestamp"])))
                else:
                    return_list.append(Comment(
                        int(data["record_id"]),
                        get_username(),
                        "user",
                        data["text"],
                        vector_to_float_list(data["vector"]),
                        datetime.fromisoformat(data["timestamp"])))
            return return_list
        
        elif mode=="log":
            responce=self._get_request_preset("user_comments/log")
            return_json=responce.json()
            return_list=[]
            for data in return_json:
                if data["is_assistant"]:
                    return_list.append(Comment(
                        int(data["record_id"]),
                        None,
                        "assistant",
                        data["text"],
                        vector_to_float_list(data["vector"]),
                        datetime.fromisoformat(data["timestamp"])))
                else:
                    return_list.append(Comment(
                        int(data["record_id"]),
                        get_username(),
                        "user",
                        data["text"],
                        vector_to_float_list(data["vector"]),
                        datetime.fromisoformat(data["timestamp"])))
                    
            return return_list

        else:
            raise ValueError("modeに変な値が入っています。")

    def get_profile(self):
        responce=self._get_request_preset("get_profile")
        data=responce.json()
        try:
            return Profile(data["profile_summary"],data["last_updated"])
        except:
            print("ユーザーのプロフィールを取得できませんでした。Noneを返します。")
            return None

    def get_topic(self,stream_id=0):
        """
        - stream_idを入力すると指定の配信のユーザーのトピックを取得できる
        - 0の場合、指定しないことを意味する
        """
        responce=self._post_request_preset("get_topic",{"stream_id":stream_id})
        data=responce.json()
        try:
            return [Topic(element["topics"],vector_to_float_list(element["vector"]))for element in data]
        except:
            print("トピックを取得できませんでした。Noneを返します。")
            return None

    def search(self,mode):
        """
        - mode "user"か"stream"を入力して、userのログ検索かstreamのログ検索を分ける
        """
        if mode=="user":
            self._post_request_preset()
        elif mode=="stream":
            self._post_request_preset()
        else:
            print("modeに変な値が入っています。Noneを返します。")
            return None

def get_token(db_url:str,web_url:str)->str:
    """
    public_database用のトークンを取得する。
    初回のインスタンス作成時のみ外部で呼ぶ
    2回目以降はpublicdatabase内でログイン処理を呼ぶ
    """
    service_id = "chapa_user"
    username = "user"
    token=keyring.get_password(service_id,username)
    responce = requests.get(headers={"Authorization": f"Bearer {token}"},url=f"{db_url}/check")
    print(responce.status_code)

    if responce.status_code==200:
        payload = jwt.decode(token, options={"verify_signature": False})
        user_name = payload.get("name")
        if not os.path.exists(get_app_dir("userprofile.json")) :
            _create_user_profile()
        with open(get_app_dir("userprofile.json"),"r+",encoding="UTF-8")as f:
            data=json.load(f)
            data["username"]=user_name
            f.seek(0)
            json.dump(data,f)
            f.truncate()
        return token

    elif responce.status_code==404:
        raise ValueError("db_urlが間違っています。")
    else:
        token=login(web_url)
        keyring.set_password(service_id,username,token)

        payload = jwt.decode(token, options={"verify_signature": False})
        user_name = payload.get("name")
        with open(get_app_dir("userprofile.json"),"r+",encoding="UTF-8")as f:
            data=json.load(f)
            data["username"]=user_name
            f.seek(0)
            json.dump(data,f)
            f.truncate()
            
        return token
    
def _create_user_profile():
    if not os.path.isfile(get_app_dir("userprofile.json")):
        with open(get_app_dir("userprofile.json"),"w",encoding="UTF-8")as f:
            data={
                "username":None,
                "last_updated":datetime.now().isoformat(),
                "profile_summary":None
                  }
            json.dump(data,f)

if __name__=="__main__":
    #db=public_database("https://chapa-api-three.vercel.app","https://commentsite.vercel.app")
    print(datetime.fromisoformat('2026-11-08T01:52:25.419633+00:00'))
    date=datetime.fromisoformat('2026-11-08 01:52:25')
    tz=timezone.utc
    if date.tzinfo is None:
        date = date.replace(tzinfo=tz)
    print(date)
    #db.create_table("aaa")2026-11-08T01:52:25.419633+00:00
    #db.conversation_save() これはprompt_analyzeからテストしたほうがいいかも
    #p=db.get_comment("log")
    #print(len(p))
    #print(type(p[0].vector))
    #db.memory_update()
    #db.search()
