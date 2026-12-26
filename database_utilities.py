"""
データベースに関数操作について個別にクラスにまとめたユーティリティ
このファイルのクラスを使う際には、init()メソッドを必ず実行していること
"""
from database_access import private_database,public_database,stream_database,database
from type_list import *
import hdbscan
import numpy as np
import socket
import json
import asyncio
import sys
import traceback
from typing import TYPE_CHECKING,Literal
from utilties import run_with_error_handling,get_app_dir

if TYPE_CHECKING:# Clusteringの型チェックのため
    import new_LLM
private_database_instance=None
public_database_instance=None
stream_database_instance=None

def init(db_url,web_url,stream_id=None):
    """
    DBインスタンスの生成
    このファイルのインスタンスを生成するまえに実行
    """
    global private_database_instance
    global public_database_instance
    global stream_database_instance
    private_database_instance=private_database(get_app_dir("memory.db"))
    public_database_instance=public_database(db_url,web_url)
    if stream_id:
        stream_database_instance=stream_database(stream_id)

def internet_access(host: str = "1.1.1.1", port: int = 53, timeout: float = 3.0) -> bool: 
    """
    1.1.1.1 の 53番ポート（DNS）にTCP接続を試みる
    """
    try:
        socket.setdefaulttimeout(timeout)
        # ソケットを作成して接続テスト
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.connect((host, port))
            return True
    except OSError:
        return False

class Save_anythings():
    """
    会話を自動で適切な保存領域に保存するためのもの
    """
    def __init__(self):
        global private_database_instance
        global public_database_instance
        global stream_database_instance
        self.private_database=private_database_instance
        self.save_id=asyncio.Queue[int](maxsize=10) #とりあえず10
        self.public_database=public_database_instance
        self.stream_database=stream_database_instance

    async def conversation_save(self,data:Message,vector:list[float]):
        """
        publicかprivateかどっちのデータベースに送ればいいのか判定する。
        適したデータベースに保存する。
        """
        loop=asyncio.get_running_loop()
        try:
            match data.authority:
                case "private":
                    if data.is_assistant:
                        await loop.run_in_executor(
                            None,
                            run_with_error_handling,
                            self.private_database.conversation_save,
                            data.content,
                            vector,
                            True,
                            data.detail
                        )
                    else:
                        await loop.run_in_executor(
                            None,
                            run_with_error_handling,
                            self.private_database.conversation_save,
                            data.content,
                            vector,
                            False,
                            data.detail
                        )
                case "public":
                    if data.is_assistant:
                        save_id=await self.save_id.get()
                        if save_id:
                            await loop.run_in_executor(
                                None,
                                run_with_error_handling,
                                self.public_database.conversation_save,
                                data.content,
                                vector,
                                data.authority,
                                save_id,
                                data.detail
                            )
                        else:
                            raise ValueError("assistantの回答は必ずuserの回答の後にDBに保存する必要があります")
                    else:
                        temp=await loop.run_in_executor(
                            None,
                            run_with_error_handling,
                            self.public_database.conversation_save,
                            data.content,
                            vector,
                            data.authority,
                            False,
                            data.detail
                        )
                        await self.save_id.put(temp)

                case "stream":
                    if data.is_assistant:
                            await loop.run_in_executor(
                                None,
                                run_with_error_handling,
                                self.stream_database.conversation_save,
                                data.user_name,
                                data.content,
                                vector,
                                data.authority,
                                data.detail,
                                True
                            )
                    else:
                        temp=await loop.run_in_executor(
                            None,
                            run_with_error_handling,
                            self.stream_database.conversation_save,
                            data.user_name,
                            data.content,
                            vector,
                            data.authority,
                            data.detail
                        )

                case _:
                    raise ValueError(f"authorityに不明な値があります: {data.authority}")
        except Exception as e:
            print(
                f"[database_utilities] conversation_save でエラーが発生しました (authority={data.authority}, is_assistant={data.is_assistant}): {e}",
                file=sys.stderr
            )
            traceback.print_exc(file=sys.stderr)
            raise


class Get_content():
    """
    短期記憶を確保するためのもの
    """
    def __init__(self):
        global private_database_instance
        global public_database_instance
        global stream_database_instance
        self.private_database=private_database_instance
        self.save_id=asyncio.Queue[int](maxsize=10) #とりあえず10
        self.public_database=public_database_instance
        self.stream_database=stream_database_instance

    def get_content(self,authority:Literal["private","public","stream"]):
        match authority:
            case "private":
                comments=self.private_database.get_comment("log")+self.public_database.get_comment("log")
                latest_30:list[Comment] = sorted(comments, 
                        key=lambda x: x.timestamp, # 辞書やタプルからタイムスタンプの要素を指定
                        reverse=True
                    )[:30]
                return latest_30
                
            case "public":
                return self.public_database.get_comment("log")
            case "stream":
                return self.stream_database.get_comment("log")
            case _:
                raise ValueError("authorityに不明な値があります")

    def get_user_profile(self,authority:Literal["private","public","stream"]):
        """
        ユーザーのプロフィールを取得する。ただし、stream権限の場合は、前回の配信の要約を取得します。
        """
        match authority:
            case "private":
                return self.private_database.get_profile()
            case "public":
                return self.public_database.get_profile()
            case "stream":
                print("注意！この場合前回の配信の要約を取得します。")
                return self.stream_database.get_profile()
            case _:
                raise ValueError("authorityに不明な値があります")

class Clustering:
    """
    クラスタリング処理についてまとめたもの
    """

    def _clustering(self,llm:"new_LLM.LLMProvider",data:list[Comment],topics:list[Topic])->list[Topic]:
        """
        ## クラスタリング
        ベクトルデータを渡すとクラスタリングする
        - llm LLMを内部で使用するためのインスタンスを渡す
        - data これからクラスタリングするコメントのリスト
        - centorid_vctors それぞれのクラスタの平均ベクトル
        """
        return_list=[]
        labels=[]
        if llm==None:
            raise ValueError("このメソッドを使用する場合はllmの値を入力してください")
        
        if not all(isinstance(i.vector,(list,tuple,np.ndarray)) for i in data):
            raise TypeError("Comment.vectorはlist[float]である必要があります")
        
        data_vectors=[i.vector for i in data]#ベクトルデータだけをとりだす。
        data_ids=[i.record_id for i in data]
        data_vectors=np.array(data_vectors,dtype=np.float32)
        data_ids=np.array(data_ids,dtype=np.int64) #計算ではなくdata_ids[labels==lebal]をつかうため
        data_normalized = data_vectors / np.linalg.norm(data_vectors,axis=1,keepdims=True)
        if topics:
            centroids=[i.vector for i in topics]
            centroids=np.array(centroids,dtype=np.float32)
            centroids_normalized = centroids / np.linalg.norm(centroids,axis=1,keepdims=True)
            inner_product=data_normalized  @ centroids_normalized.T
            mask = (inner_product >= 0.2) & (inner_product <= 0.7)#ノイズでも既存のクラスタにも属さないと思われる要素を探すためのマスク
            count = int(np.sum(mask))
        else:
            count= 999#クラスタリングを必ず行う

        if  data_vectors.shape[0] <5:
            print("警告：元となるコメント数が少ないです。")
            print("このクラスタリング処理を省略します")
            return []
        
        if count > 10:
            clusterer = hdbscan.HDBSCAN(min_cluster_size=5,metric='euclidean')
            labels = clusterer.fit_predict(data_normalized) 
            #print(labels)
            kind_labels=set(labels)

            for label in kind_labels:
                if label==-1:
                    continue
                cluster_vecs =  data_normalized[labels == label]
                cluster_ids = data_ids[labels ==label]
                cluster_items = [comment for comment, l in zip(data, labels) if l == label]
                centroid = np.mean(cluster_vecs, axis=0)
                centroid = centroid / np.linalg.norm(centroid)
                summary=llm.create_summary(cluster_items)
                return_list.append(Topic(summary,centroid.tolist(),cluster_ids.tolist()))
            
            if return_list==[]:
                print("Warning! クラスタリングができなかったので、ユーザー情報が更新されない可能性があります")
            return return_list
        else:
            #とりあえずなにもしない閾値によっても挙動が変わると思うので
            return []
    
    def stream_clustering(self,llm:"new_LLM.LLMProvider",stream_id:int,stream_name:str):
        """
        配信データのクラスタリング
        """
        database=stream_database(stream_id)
        data=database.get_comment("summary")
        topics=database.get_topic(stream_id)
        stream_summary=llm.create_summary(data)
        clustering_result=self._clustering(llm,data,topics)
        if not clustering_result==[]:
            database.memory_update(stream_name,stream_summary,clustering_result)

    def user_clustering(self,llm:"new_LLM.LLMProvider",db_url:str,web_url:str):
        """
        ユーザーデータのクラスタリング
        """
        topics=None
        database1=public_database(db_url,web_url)
        data=database1.get_comment("summary")
        if data:
            topics=database1.get_topic()
            clustering_result=self._clustering(llm,data,topics)
            if not clustering_result==[]:
                user_summary=llm.create_summary(data)
                database1.memory_update(user_summary,clustering_result)

        database2=private_database(get_app_dir("memory.db"))
        data2=database2.get_comment("summary")
        data.extend(data2)
        if data:
            topics2=database2.get_topic()
            if topics:
                topics.extend(topics2)
            else:
                topics=topics2
            user_summary=llm.create_summary(data)
            clustering_result=self._clustering(llm,data,topics)
            if not clustering_result==[]:
                database2.memory_update(user_summary,clustering_result)

if __name__=="__main__":
    cluster1=Clustering()
    print(cluster1.stream_clustering())
    #private_database1=private_database("memory.db")
    #public_database1=public_database("https://chapa-api-three.vercel.app")
    
