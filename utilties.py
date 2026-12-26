"""
エラーをしっかりキャッチするためのプログラム
"""
import sys
import traceback
import os

def run_with_error_handling(func, *args, **kwargs):
    """
    別スレッドで実行される関数をラップし、例外発生時にトレースバックを標準エラー出力に出力して再送出する。
    別スレッド実行時にエラーがぬりつぶされるのを防止する。
    """
    try:
        return func(*args, **kwargs)
    except Exception as e:
        func_name = getattr(func, "__name__", str(func))
        print(f"[database_utilities] 別スレッド実行時エラー ({func_name}): {e}", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        raise

def get_app_dir(file_name:str):
    """
    ファイルを参照する場合にこのメソッドを使用して、ルートのパスを取得する。
    引数にdataファルダにある、ファイル名を入力する
    """
    if getattr(sys, 'frozen', False):
        # --add-data で同梱されたフォルダ（_internal）のパスを返す
        return os.path.join(sys._MEIPASS,"data",file_name)
    else:
        # 通常のPythonスクリプトとして実行している場合
        root=os.path.dirname(os.path.abspath(__file__))
        return os.path.join(root,"data",file_name)
