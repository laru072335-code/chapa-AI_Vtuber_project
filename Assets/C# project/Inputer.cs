using UnityEngine;
using NativeWebSocket;
using System.Threading.Tasks;
using TMPro;
using UnityEngine.UI;
using MessagePack;

public class Inputer : MonoBehaviour
{
    [SerializeField]
    private WebSocketScript webSocketScript;

    [SerializeField] private TMP_InputField inputField;//input

    [SerializeField] private Button send;//送信用ボタン

    [SerializeField] private TMP_Dropdown dropdown;

    private bool isSending = false;
    private string mode;


    private void Start()
    {
        send.onClick.AddListener(OnClickSend);

    }
    private async void OnClickSend()
    {
        if (isSending) return;
        if (string.IsNullOrWhiteSpace(inputField.text)) return;

        isSending = true;
        try
        {
            if (dropdown.value == 0)// privateが0
            {
                mode = "private";
            }
            else
            {
                mode = "public";
            }
            string prompt = inputField.text;
            inputField.text = "";
            await SendInputMessage(prompt, mode);
            inputField.ActivateInputField();
        }
        finally
        {
            isSending = false;
        }
    }

    /// <summary>
    /// WebSocketの状態を確認した上でメッセージを送信するメソッド
    /// </summary>
    public async Task SendInputMessage(string prompt, string mode)
    {
        if (webSocketScript == null)
        {
            Debug.LogError("[Inputer] NewWebSocketScript の参照が設定されていません。");
            return;
        }
        Message message = new Message(prompt, mode);
        byte[] bytes = MessagePackSerializer.Serialize(message);

        // 状態（ws_states）を確認
        WebSocketState currentState = webSocketScript.State;
        Debug.Log($"[Inputer] 現在のWebSocket状態: {currentState}");

        if (currentState == WebSocketState.Open)
        {
            Debug.Log($"[Inputer] メッセージを送信します: {message}");
            await webSocketScript.SendBytesAsync(bytes);
        }
        else
        {
            Debug.LogWarning($"[Inputer] 送信できませんでした。接続が開いていません (状態: {currentState})");
        }
        inputField.ActivateInputField();
    }

    /// <summary>
    /// 外部から現在の接続状態を取得するためのメソッド
    /// </summary>
    public WebSocketState GetWebSocketState()
    {
        return webSocketScript != null ? webSocketScript.State : WebSocketState.Closed;
    }

    /// <summary>
    /// 接続中かどうかを判定するメソッド
    /// </summary>
    public bool IsConnected()
    {
        return webSocketScript != null && webSocketScript.IsConnected;
    }
}
