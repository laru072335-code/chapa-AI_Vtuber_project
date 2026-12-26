"""
全ての処理がどのような順番で処理されるかを管理するマネージャー
また、小さなAPIを投げたりそれぞれのクラスからの返り値を受け取るスクリプト
メモ:トークンで終了するようにしたい
"""
import subprocess
from prompt_analyze import Analyze
import sound_engine
from LLM import LLMProvider
from database_utilities import Clustering,init
from server import server 
import asyncio
import httpx
from httpx import AsyncClient 
import os
from type_list import *
from utilties import get_app_dir
import traceback
import sys
import psutil
import shlex
import platform

class Booting_And_Shutdown:
    """macOS / Windows / Linux の外部アプリ起動・終了をまとめるクラス"""

    def __init__(self):
        self.soft_name_list: list[str] = []
        # LinuxでPopen起動したプロセスの参照（起動名/パス -> Popen）
        self._linux_procs: dict[str, subprocess.Popen] = {}

    # ---------------- macOS ----------------
    def Mac_open_other_app(self, soft_name: str):
        """macでの起動について自動化したもの"""
        self.soft_name_list.append(soft_name)
        subprocess.run(["open", "-a", soft_name], check=False)

    def Mac_shutdown(self):
        """macでの終了について自動化したもの"""
        for soft_name in self.soft_name_list:
            subprocess.run(["osascript", "-e", f'quit app "{soft_name}"'], check=False)
        self.soft_name_list.clear()

    # ---------------- Windows ----------------
    def Window_open_other_app(self, path: str):
        """windowsでの起動について自動化したもの"""
        self.soft_name_list.append(path)
        os.startfile(path)

    def Window_shutdown(self):
        """windowsでの終了について自動化したもの"""
        for soft_name in self.soft_name_list:
            target = soft_name.lower()
            for proc in psutil.process_iter(["name", "exe"]):
                try:
                    exe_path = proc.info.get("exe")
                    proc_name = proc.info.get("name")
                    if (exe_path and exe_path.lower() == target) or (
                        proc_name and proc_name.lower() == target
                    ):
                        proc.kill()  # 強制終了（taskkill /F 相当）
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
        self.soft_name_list.clear()

    #Linux
    def Linux_open_other_app(self, path: str, args: list[str] | None = None):
        """linuxでの起動について自動化したもの（パス名前提）"""
        real_path = os.path.realpath(path)
        self.soft_name_list.append(real_path)

        cmd = [real_path, *(args or [])]
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        self._linux_procs[real_path] = proc

    def Linux_shutdown(self, force: bool = False):
        """linuxでの終了について自動化したもの"""
        for target_path in self.soft_name_list:
            real_target = os.path.realpath(target_path).lower()

            proc = self._linux_procs.pop(target_path, None)
            if proc is not None and proc.poll() is None:
                try:
                    proc.kill() if force else proc.terminate()
                    if not force:
                        proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()

            for proc_info in psutil.process_iter(["pid", "exe"]):
                try:
                    exe_path = proc_info.info.get("exe")
                    if exe_path and os.path.realpath(exe_path).lower() == real_target:
                        proc_info.kill() if force else proc_info.terminate()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass

        self.soft_name_list.clear()


    def loading(self)->Settings:
        """
        設定の読み込みを行うもの
        """
        setting=Settings.from_json(get_app_dir("setting.jsonc"))
        #ここで各種設定を返すようにする。
        return setting
    
    async def before_check(self,Client : AsyncClient,sound_engine_object : sound_engine.SoundProvider)->None:
        """
        音声合成エンジンが起動できているかの確認
        実行が完了すると、音声合成エンジンが起動できている
        """
        while not (await sound_engine_object.is_ready(Client)):
            await asyncio.sleep(0.1)

async def main():
    """
    ここで色々な初期設定の反映と、非同期処理の設定
    """
    Os=platform.system()

    booting_and_shutdown=Booting_And_Shutdown()

    setting_data=booting_and_shutdown.loading()
    if setting_data.stream_id and (not setting_data.stream_name):
        raise ValueError("stream_nameを設定してください。")
    
    init(setting_data.DB_API,setting_data.WEB_URL,setting_data.stream_id)

    client_task = asyncio.to_thread(AsyncClient)
    analyze_task = asyncio.to_thread(Analyze)
    llm_task = asyncio.to_thread(LLMProvider, setting_data)
    if setting_data.ai_start:
        cmd=shlex.split(setting_data.ai_start)
        process=await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        )
        print(process.returncode)
    # 4つの処理の完了を同時に待つ
    Client, analyze, llm = await asyncio.gather(
        client_task, analyze_task, llm_task
    )

    match setting_data.soundEngine:
        case "voicevox":
            voice=sound_engine.VOICEVOXProvider()
            if Os=="Windows":
                booting_and_shutdown.Window_open_other_app(setting_data.SoundEngine_path)
            elif Os=="Darwin":
                booting_and_shutdown.Mac_open_other_app("VOICEVOX")
            elif Os =="Linux":
                booting_and_shutdown.Linux_open_other_app(setting_data.SoundEngine_path)

        case "aivis":
            voice=sound_engine.AivisProvider()

        case"coeiroink":
            voice=sound_engine.COEIROINKProvider()

        case _:
            raise ValueError("SoundEngineは現在、voicevox,aivisspeech,coerioinkにしか対応していません。いずれかを入力してください。")

    await Booting_And_Shutdown.before_check(Client,voice)

    #簡単な部分だけ型を厳密にしている
    comments_subtitle_queue=asyncio.Queue[Message](maxsize=setting_data.max_queue_size)
    comments_answer_queue=asyncio.Queue[Message](maxsize=setting_data.max_queue_size)
    comments_analyze_queue=asyncio.Queue[Message](maxsize=setting_data.max_queue_size)
    answer_analyze_queue=asyncio.Queue[Message](maxsize=setting_data.max_queue_size)
    viseme_queue=asyncio.Queue[list[list]](maxsize=setting_data.max_queue_size)
    answer_subtitle_queue=asyncio.Queue[Message](maxsize=setting_data.max_queue_size)#これstr型のキューの方がいいかも
    au_queue=asyncio.Queue(maxsize=setting_data.max_queue_size)
    answer_voice_queue=asyncio.Queue(maxsize=setting_data.max_queue_size)
    sound_play_queue=asyncio.Queue(maxsize=setting_data.max_queue_size)

    worker=[
            asyncio.create_task(server.main(setting_data.port)),
            asyncio.create_task(analyze.analyze_and_memory(comments_analyze_queue)),
            asyncio.create_task(llm.create_comment(
                comments_answer_queue,
                answer_voice_queue,
                answer_analyze_queue,
                answer_subtitle_queue)),
            asyncio.create_task(analyze.analyze_and_memory(answer_analyze_queue,au_queue)),
            asyncio.create_task(voice.generate_voice(
                Client,
                setting_data.speaker,
                answer_voice_queue,
                sound_play_queue,
                viseme_queue)),
            asyncio.create_task(server.send_viseme(viseme_queue)),
            asyncio.create_task(server.send_subtitle(comments_subtitle_queue,answer_subtitle_queue)),
            asyncio.create_task(server.send_au(au_queue)),
            asyncio.create_task(server.send_sound(sound_play_queue))
        ]
    
    print("Ctrl+Cで終了します。また、エラーが出た場合強制終了します。")
    try:
        await asyncio.gather(*worker)
    
    except (KeyboardInterrupt,asyncio.CancelledError):    
        print("正常な",end="")
        clusterer=Clustering()
        if Os=="Windows":
            booting_and_shutdown.Window_shutdown()
        elif Os=="Darwin":
            booting_and_shutdown.Mac_shutdown()
        elif Os =="Linux":
            booting_and_shutdown.Linux_shutdown()
        else:
            raise NotImplementedError(f"このアプリは{sys.platform}環境ではサポートされていないはずです。")
        
        for t in worker:
            if not t.done():
                t.cancel()
        print("記憶整理開始")
        if setting_data.stream_id:
            clusterer.stream_clustering(llm,setting_data.stream_id,setting_data.stream_name)
        else:
            clusterer.user_clustering(llm,setting_data.DB_API,setting_data.WEB_URL)
        cmd=shlex.split(setting_data.ai_stop)
        process=await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        )

    except httpx.ReadTimeout:
        print("接続がタイムアウトしました。パソコンのスペックが足りていないか、リクエストの数が多すぎます。")
        traceback.print_exc()
        if Os=="Windows":
            booting_and_shutdown.Window_shutdown()
        elif Os=="Darwin":
            booting_and_shutdown.Mac_shutdown()
        elif Os =="Linux":
            booting_and_shutdown.Linux_shutdown()
        else:
            raise NotImplementedError(f"このアプリは{sys.platform}環境ではサポートされていないはずです。")
        if setting_data.ai_stop:
            cmd=shlex.split(setting_data.ai_stop)
            process=await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
            )

    except Exception as e:
        print(f"異常なエラー({e})",end="")
        traceback.print_exc() 
        if Os=="Windows":
            booting_and_shutdown.Window_shutdown()
        elif Os=="Darwin":
            booting_and_shutdown.Mac_shutdown()
        elif Os =="Linux":
            booting_and_shutdown.Linux_shutdown()
        else:
            raise NotImplementedError(f"このアプリは{sys.platform}環境ではサポートされていないはずです。")
        if setting_data.ai_stop:
            cmd=shlex.split(setting_data.ai_stop)
            process=await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
            )

    finally:
        for t in worker:
            if not t.done():
                t.cancel()
        print("シャットダウン")    

#エントリーポイント
if __name__=="__main__":
    asyncio.run(main())
    
