#include <windows.h>
#include <commctrl.h>
#include <string>
#include <vector>
#include <fstream>
#include <sstream>
#include <iostream>
#include <process.h>

#pragma comment(linker, ""/manifestdependency:type='win32' name='Microsoft.Windows.Common-Controls' version='6.0.0.0' processorArchitecture='*' publicKeyToken='6595b64144ccf1df' language='*'")

// 消息定义
#define WM_NOTIFYICONMSG (WM_USER + 1)

// 全局变量
HINSTANCE hInst;
HWND hMainWnd, hConfigCombo, hStartBtn, hStopBtn, hLogEdit, hStatusLabel, hRefreshBtn, hBrowseBtn, hCreateSampleBtn;
HANDLE hProcess = NULL;
HANDLE hThread = NULL;
bool isRunning = false;
std::wstring currentConfig;
std::vector<std::wstring> configFiles;
NOTIFYICONDATA nid;
bool isMinimizedToTray = false;

// 函数声明
LRESULT CALLBACK WndProc(HWND, UINT, WPARAM, LPARAM);
void CreateControls(HWND hWnd);
void UpdateConfigList();
void StartClient();
void StopClient();
void Log(const std::wstring& message);
void CreateSampleConfig();
DWORD WINAPI RunClient(LPVOID lpParam);
bool FileExists(const std::wstring& path);
void InitTrayIcon(HWND hWnd);
void ShowTrayIcon();
void HideTrayIcon();
void ShowContextMenu(HWND hWnd);
bool SetAutoStart(bool enable);
bool UnsetAutoStart();

// 主函数
int WINAPI WinMain(HINSTANCE hInstance, HINSTANCE hPrevInstance, LPSTR lpCmdLine, int nCmdShow)
{
    hInst = hInstance;

    // 注册窗口类
    WNDCLASSEX wcex;
    wcex.cbSize = sizeof(WNDCLASSEX);
    wcex.style = CS_HREDRAW | CS_VREDRAW;
    wcex.lpfnWndProc = WndProc;
    wcex.cbClsExtra = 0;
    wcex.cbWndExtra = 0;
    wcex.hInstance = hInstance;
    wcex.hIcon = LoadIcon(hInstance, IDI_APPLICATION);
    wcex.hCursor = LoadCursor(NULL, IDC_ARROW);
    wcex.hbrBackground = CreateSolidBrush(RGB(26, 26, 46)); // 深色背景
    wcex.lpszMenuName = NULL;
    wcex.lpszClassName = L"FRPClient";
    wcex.hIconSm = LoadIcon(wcex.hInstance, IDI_APPLICATION);

    if (!RegisterClassEx(&wcex))
    {
        MessageBox(NULL, L"注册窗口类失败", L"错误", MB_ICONERROR);
        return 1;
    }

    // 创建主窗口
    hMainWnd = CreateWindow(
        L"FRPClient",
        L"FRP 客户端",
        WS_OVERLAPPEDWINDOW,
        CW_USEDEFAULT, CW_USEDEFAULT, 600, 500,
        NULL, NULL, hInstance, NULL
    );

    if (!hMainWnd)
    {
        MessageBox(NULL, L"创建窗口失败", L"错误", MB_ICONERROR);
        return 1;
    }

    // 显示窗口
    ShowWindow(hMainWnd, nCmdShow);
    UpdateWindow(hMainWnd);

    // 消息循环
    MSG msg;
    while (GetMessage(&msg, NULL, 0, 0))
    {
        TranslateMessage(&msg);
        DispatchMessage(&msg);
    }

    return (int)msg.wParam;
}

// 窗口过程
LRESULT CALLBACK WndProc(HWND hWnd, UINT message, WPARAM wParam, LPARAM lParam)
{
    switch (message)
    {
    case WM_CREATE:
        CreateControls(hWnd);
        UpdateConfigList();
        InitTrayIcon(hWnd);
        break;
    case WM_SYSCOMMAND:
        if (wParam == SC_MINIMIZE)
        {
            // 最小化到托盘
            ShowWindow(hWnd, SW_HIDE);
            isMinimizedToTray = true;
            return 0;
        }
        break;
    case WM_CLOSE:
        if (isRunning)
        {
            if (MessageBox(hWnd, L"客户端仍在运行，确定要退出吗？", L"确认", MB_YESNO | MB_ICONQUESTION) == IDYES)
            {
                StopClient();
                HideTrayIcon();
                DestroyWindow(hWnd);
            }
        }
        else
        {
            HideTrayIcon();
            DestroyWindow(hWnd);
        }
        return 0;
    case WM_DESTROY:
        if (isRunning)
        {
            StopClient();
        }
        HideTrayIcon();
        PostQuitMessage(0);
        break;
    case WM_NOTIFYICONMSG:
        {
            switch (lParam)
            {
            case WM_LBUTTONDBLCLK:
                // 双击托盘图标显示窗口
                ShowWindow(hMainWnd, SW_SHOW);
                SetForegroundWindow(hMainWnd);
                isMinimizedToTray = false;
                break;
            case WM_RBUTTONDOWN:
                // 右键点击显示上下文菜单
                ShowContextMenu(hWnd);
                break;
            }
        }
        break;
    case WM_COMMAND:
        {
            int wmId = LOWORD(wParam);
            switch (wmId)
            {
            case 1001: // 启动按钮
                StartClient();
                break;
            case 1002: // 停止按钮
                StopClient();
                break;
            case 1003: // 退出按钮
                if (isRunning)
                {
                    if (MessageBox(hWnd, L"客户端仍在运行，确定要退出吗？", L"确认", MB_YESNO | MB_ICONQUESTION) == IDYES)
                    {
                        StopClient();
                        PostQuitMessage(0);
                    }
                }
                else
                {
                    PostQuitMessage(0);
                }
                break;
            case 1004: // 刷新按钮
                UpdateConfigList();
                break;
            case 1005: // 浏览按钮
                {
                    OPENFILENAME ofn;
                    TCHAR szFile[MAX_PATH] = { 0 };

                    ZeroMemory(&ofn, sizeof(ofn));
                    ofn.lStructSize = sizeof(ofn);
                    ofn.hwndOwner = hWnd;
                    ofn.lpstrFile = szFile;
                    ofn.nMaxFile = sizeof(szFile);
                    ofn.lpstrFilter = L"配置文件 (*.toml;*.ini;*.conf)\0*.toml;*.ini;*.conf\0TOML 文件 (*.toml)\0*.toml\0INI 文件 (*.ini)\0*.ini\0所有文件 (*.*)\0*.*\0";
                    ofn.nFilterIndex = 1;
                    ofn.lpstrFileTitle = NULL;
                    ofn.nMaxFileTitle = 0;
                    ofn.lpstrInitialDir = NULL;
                    ofn.Flags = OFN_PATHMUSTEXIST | OFN_FILEMUSTEXIST;

                    if (GetOpenFileName(&ofn))
                    {
                        std::wstring filePath = szFile;
                        size_t lastSlash = filePath.find_last_of(L'\\');
                        if (lastSlash != std::wstring::npos)
                        {
                            std::wstring fileName = filePath.substr(lastSlash + 1);
                            // 检查文件是否已经在列表中
                            int count = SendMessage(hConfigCombo, CB_GETCOUNT, 0, 0);
                            int existingIndex = -1;
                            for (int i = 0; i < count; i++)
                            {
                                int length = SendMessage(hConfigCombo, CB_GETLBTEXTLEN, i, 0);
                                std::wstring buffer(length + 1, 0);
                                SendMessage(hConfigCombo, CB_GETLBTEXT, i, (LPARAM)buffer.data());
                                if (buffer == fileName)
                                {
                                    existingIndex = i;
                                    break;
                                }
                            }
                            if (existingIndex == -1)
                            {
                                // 添加到组合框
                                int newIndex = SendMessage(hConfigCombo, CB_ADDSTRING, 0, (LPARAM)fileName.c_str());
                                SendMessage(hConfigCombo, CB_SETCURSEL, newIndex, 0);
                                configFiles.push_back(fileName);
                            }
                            else
                            {
                                // 选择已存在的项
                                SendMessage(hConfigCombo, CB_SETCURSEL, existingIndex, 0);
                            }
                            currentConfig = fileName;
                        }
                    }
                }
                break;
            case 1006: // 创建示例按钮
                CreateSampleConfig();
                UpdateConfigList();
                break;
            case 1007: // 配置组合框
                if (HIWORD(wParam) == CBN_SELCHANGE)
                {
                    int index = SendMessage(hConfigCombo, CB_GETCURSEL, 0, 0);
                    if (index != CB_ERR && index < configFiles.size())
                    {
                        currentConfig = configFiles[index];
                    }
                }
                break;
            case 1001: // 显示窗口（从托盘菜单）
                ShowWindow(hMainWnd, SW_SHOW);
                SetForegroundWindow(hMainWnd);
                isMinimizedToTray = false;
                break;
            case 1002: // 停止客户端（从托盘菜单）
                StopClient();
                break;
            case 1003: // 启动客户端（从托盘菜单）
                StartClient();
                break;
            case 1004: // 退出（从托盘菜单）
                if (isRunning)
                {
                    if (MessageBox(hWnd, L"客户端仍在运行，确定要退出吗？", L"确认", MB_YESNO | MB_ICONQUESTION) == IDYES)
                    {
                        StopClient();
                        HideTrayIcon();
                        PostQuitMessage(0);
                    }
                }
                else
                {
                    HideTrayIcon();
                    PostQuitMessage(0);
                }
                break;
            case 1005: // 取消自动启动
                if (UnsetAutoStart())
                {
                    MessageBox(hWnd, L"已取消自动启动", L"成功", MB_ICONINFORMATION);
                }
                else
                {
                    MessageBox(hWnd, L"取消自动启动失败", L"错误", MB_ICONERROR);
                }
                break;
            case 1006: // 设置自动启动
                if (SetAutoStart(true))
                {
                    MessageBox(hWnd, L"已设置自动启动", L"成功", MB_ICONINFORMATION);
                }
                else
                {
                    MessageBox(hWnd, L"设置自动启动失败", L"错误", MB_ICONERROR);
                }
                break;
            default:
                break;
        }
        }
        break;
    case WM_DESTROY:
        if (isRunning)
        {
            StopClient();
        }
        PostQuitMessage(0);
        break;
    default:
        return DefWindowProc(hWnd, message, wParam, lParam);
    }
    return 0;
}

// 创建控件
void CreateControls(HWND hWnd)
{
    // 主框架
    HWND hMainFrame = CreateWindowEx(
        0, L"Static", NULL,
        WS_CHILD | WS_VISIBLE,
        10, 10, 580, 460,
        hWnd, NULL, hInst, NULL
    );
    SetWindowLong(hMainFrame, GWL_STYLE, GetWindowLong(hMainFrame, GWL_STYLE) & ~SS_SIMPLE);
    SetBkColor(GetDC(hMainFrame), RGB(26, 26, 46));

    // 配置文件选择框架
    HWND hConfigFrame = CreateWindowEx(
        0, L"Static", L"配置文件",
        WS_CHILD | WS_VISIBLE | SS_LEFT,
        10, 10, 560, 80,
        hMainFrame, NULL, hInst, NULL
    );
    SetBkColor(GetDC(hConfigFrame), RGB(26, 26, 46));
    SetTextColor(GetDC(hConfigFrame), RGB(255, 255, 255));

    // 配置文件组合框
    hConfigCombo = CreateWindowEx(
        0, L"ComboBox", NULL,
        WS_CHILD | WS_VISIBLE | CBS_DROPDOWNLIST | CBS_HASSTRINGS,
        20, 30, 300, 200,
        hConfigFrame, (HMENU)1007, hInst, NULL
    );
    SendMessage(hConfigCombo, CB_ADDSTRING, 0, (LPARAM)L"请选择配置文件");
    SendMessage(hConfigCombo, CB_SETCURSEL, 0, 0);

    // 按钮
    hRefreshBtn = CreateWindow(
        L"Button", L"刷新",
        WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON,
        330, 30, 60, 23,
        hConfigFrame, (HMENU)1004, hInst, NULL
    );

    hBrowseBtn = CreateWindow(
        L"Button", L"浏览",
        WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON,
        400, 30, 60, 23,
        hConfigFrame, (HMENU)1005, hInst, NULL
    );

    hCreateSampleBtn = CreateWindow(
        L"Button", L"创建示例",
        WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON,
        470, 30, 80, 23,
        hConfigFrame, (HMENU)1006, hInst, NULL
    );

    // 操作按钮框架
    HWND hButtonFrame = CreateWindowEx(
        0, L"Static", NULL,
        WS_CHILD | WS_VISIBLE,
        10, 100, 560, 40,
        hMainFrame, NULL, hInst, NULL
    );

    hStartBtn = CreateWindow(
        L"Button", L"启动",
        WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON,
        20, 10, 80, 23,
        hButtonFrame, (HMENU)1001, hInst, NULL
    );

    hStopBtn = CreateWindow(
        L"Button", L"停止",
        WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON | WS_DISABLED,
        110, 10, 80, 23,
        hButtonFrame, (HMENU)1002, hInst, NULL
    );

    CreateWindow(
        L"Button", L"退出",
        WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON,
        470, 10, 80, 23,
        hButtonFrame, (HMENU)1003, hInst, NULL
    );

    // 日志显示框架
    HWND hLogFrame = CreateWindowEx(
        0, L"Static", L"运行日志",
        WS_CHILD | WS_VISIBLE | SS_LEFT,
        10, 150, 560, 250,
        hMainFrame, NULL, hInst, NULL
    );
    SetBkColor(GetDC(hLogFrame), RGB(26, 26, 46));
    SetTextColor(GetDC(hLogFrame), RGB(255, 255, 255));

    // 日志文本框
    hLogEdit = CreateWindowEx(
        WS_EX_CLIENTEDGE, L"Edit", NULL,
        WS_CHILD | WS_VISIBLE | WS_VSCROLL | ES_MULTILINE | ES_READONLY,
        20, 20, 520, 210,
        hLogFrame, NULL, hInst, NULL
    );
    SendMessage(hLogEdit, EM_SETBKGNDCOLOR, 0, (LPARAM)RGB(22, 33, 62));
    SendMessage(hLogEdit, EM_SETTEXTCOLOR, 0, (LPARAM)RGB(255, 255, 255));

    // 状态标签
    HWND hStatusFrame = CreateWindowEx(
        0, L"Static", NULL,
        WS_CHILD | WS_VISIBLE,
        10, 410, 560, 30,
        hMainFrame, NULL, hInst, NULL
    );

    CreateWindow(
        L"Static", L"状态:",
        WS_CHILD | WS_VISIBLE | SS_LEFT,
        20, 5, 50, 20,
        hStatusFrame, NULL, hInst, NULL
    );

    hStatusLabel = CreateWindow(
        L"Static", L"就绪",
        WS_CHILD | WS_VISIBLE | SS_LEFT,
        70, 5, 100, 20,
        hStatusFrame, NULL, hInst, NULL
    );
    SetTextColor(GetDC(hStatusLabel), RGB(255, 255, 255));

    // 设置所有控件的背景色
    HWND hwndChild = GetWindow(hMainFrame, GW_CHILD);
    while (hwndChild)
    {
        SetBkColor(GetDC(hwndChild), RGB(26, 26, 46));
        SetTextColor(GetDC(hwndChild), RGB(255, 255, 255));
        hwndChild = GetWindow(hwndChild, GW_HWNDNEXT);
    }
}

// 更新配置文件列表
void UpdateConfigList()
{
    // 清空组合框
    SendMessage(hConfigCombo, CB_RESETCONTENT, 0, 0);
    configFiles.clear();

    // 获取当前目录
    wchar_t currentDir[MAX_PATH];
    GetCurrentDirectory(MAX_PATH, currentDir);
    std::wstring baseDir = currentDir;
    std::wstring configDir = baseDir + L"\\configs";

    // 检查configs目录是否存在，不存在则创建
    CreateDirectory(configDir.c_str(), NULL);

    // 搜索配置文件
    WIN32_FIND_DATA findData;
    HANDLE hFind;

    // 搜索baseDir中的配置文件
    std::wstring searchPath = baseDir + L"\\*.toml";
    hFind = FindFirstFile(searchPath.c_str(), &findData);
    if (hFind != INVALID_HANDLE_VALUE)
    {
        do
        {
            if (!(findData.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY))
            {
                configFiles.push_back(findData.cFileName);
                SendMessage(hConfigCombo, CB_ADDSTRING, 0, (LPARAM)findData.cFileName);
            }
        } while (FindNextFile(hFind, &findData));
        FindClose(hFind);
    }

    searchPath = baseDir + L"\\*.ini";
    hFind = FindFirstFile(searchPath.c_str(), &findData);
    if (hFind != INVALID_HANDLE_VALUE)
    {
        do
        {
            if (!(findData.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY))
            {
                configFiles.push_back(findData.cFileName);
                SendMessage(hConfigCombo, CB_ADDSTRING, 0, (LPARAM)findData.cFileName);
            }
        } while (FindNextFile(hFind, &findData));
        FindClose(hFind);
    }

    searchPath = baseDir + L"\\*.conf";
    hFind = FindFirstFile(searchPath.c_str(), &findData);
    if (hFind != INVALID_HANDLE_VALUE)
    {
        do
        {
            if (!(findData.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY))
            {
                configFiles.push_back(findData.cFileName);
                SendMessage(hConfigCombo, CB_ADDSTRING, 0, (LPARAM)findData.cFileName);
            }
        } while (FindNextFile(hFind, &findData));
        FindClose(hFind);
    }

    // 搜索configDir中的配置文件
    searchPath = configDir + L"\\*.toml";
    hFind = FindFirstFile(searchPath.c_str(), &findData);
    if (hFind != INVALID_HANDLE_VALUE)
    {
        do
        {
            if (!(findData.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY))
            {
                configFiles.push_back(findData.cFileName);
                SendMessage(hConfigCombo, CB_ADDSTRING, 0, (LPARAM)findData.cFileName);
            }
        } while (FindNextFile(hFind, &findData));
        FindClose(hFind);
    }

    searchPath = configDir + L"\\*.ini";
    hFind = FindFirstFile(searchPath.c_str(), &findData);
    if (hFind != INVALID_HANDLE_VALUE)
    {
        do
        {
            if (!(findData.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY))
            {
                configFiles.push_back(findData.cFileName);
                SendMessage(hConfigCombo, CB_ADDSTRING, 0, (LPARAM)findData.cFileName);
            }
        } while (FindNextFile(hFind, &findData));
        FindClose(hFind);
    }

    searchPath = configDir + L"\\*.conf";
    hFind = FindFirstFile(searchPath.c_str(), &findData);
    if (hFind != INVALID_HANDLE_VALUE)
    {
        do
        {
            if (!(findData.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY))
            {
                configFiles.push_back(findData.cFileName);
                SendMessage(hConfigCombo, CB_ADDSTRING, 0, (LPARAM)findData.cFileName);
            }
        } while (FindNextFile(hFind, &findData));
        FindClose(hFind);
    }

    // 如果没有配置文件，添加提示
    if (configFiles.empty())
    {
        SendMessage(hConfigCombo, CB_ADDSTRING, 0, (LPARAM)L"请选择配置文件");
    }

    // 设置默认选择
    SendMessage(hConfigCombo, CB_SETCURSEL, 0, 0);
}

// 检查文件是否存在
bool FileExists(const std::wstring& path)
{
    DWORD attributes = GetFileAttributes(path.c_str());
    return (attributes != INVALID_FILE_ATTRIBUTES && !(attributes & FILE_ATTRIBUTE_DIRECTORY));
}

// 启动客户端
void StartClient()
{
    int index = SendMessage(hConfigCombo, CB_GETCURSEL, 0, 0);
    if (index == CB_ERR || configFiles.empty())
    {
        MessageBox(hMainWnd, L"请选择配置文件！", L"错误", MB_ICONERROR);
        return;
    }

    // 检查frpc.exe是否存在
    wchar_t currentDir[MAX_PATH];
    GetCurrentDirectory(MAX_PATH, currentDir);
    std::wstring frpcPath = std::wstring(currentDir) + L"\\frpc.exe";
    if (!FileExists(frpcPath))
    {
        MessageBox(hMainWnd, L"找不到 frpc.exe！", L"错误", MB_ICONERROR);
        return;
    }

    // 获取配置文件路径
    std::wstring configName = configFiles[index];

    // 构建配置文件路径
    std::wstring configPath = std::wstring(currentDir) + L"\\" + configName;
    if (!FileExists(configPath))
    {
        // 尝试在configs目录中查找
        configPath = std::wstring(currentDir) + L"\\configs\\" + configName;
        if (!FileExists(configPath))
        {
            MessageBox(hMainWnd, L"找不到配置文件！", L"错误", MB_ICONERROR);
            return;
        }
    }

    Log(L"正在启动 FRP 客户端...");
    Log(L"使用配置: " + configName);
    SetWindowText(hStatusLabel, L"启动中...");
    EnableWindow(hStartBtn, FALSE);
    EnableWindow(hStopBtn, TRUE);

    // 创建线程启动客户端
    DWORD threadId;
    hThread = CreateThread(NULL, 0, RunClient, (LPVOID)configPath.c_str(), 0, &threadId);
    if (hThread == NULL)
    {
        Log(L"创建线程失败");
        SetWindowText(hStatusLabel, L"就绪");
        EnableWindow(hStartBtn, TRUE);
        EnableWindow(hStopBtn, FALSE);
    }
}

// 运行客户端线程
DWORD WINAPI RunClient(LPVOID lpParam)
{
    isRunning = true;
    SetWindowText(hStatusLabel, L"运行中");

    wchar_t currentDir[MAX_PATH];
    GetCurrentDirectory(MAX_PATH, currentDir);
    std::wstring frpcPath = std::wstring(currentDir) + L"\\frpc.exe";
    std::wstring configPath = (wchar_t*)lpParam;

    // 构建命令行
    std::wstring command = frpcPath + L" -c " + configPath;

    // 创建进程
    STARTUPINFO si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES | STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_HIDE;

    // 创建管道用于读取输出
    HANDLE hReadPipe, hWritePipe;
    SECURITY_ATTRIBUTES saAttr;
    saAttr.nLength = sizeof(SECURITY_ATTRIBUTES);
    saAttr.bInheritHandle = TRUE;
    saAttr.lpSecurityDescriptor = NULL;

    if (!CreatePipe(&hReadPipe, &hWritePipe, &saAttr, 0))
    {
        Log(L"创建管道失败");
        goto cleanup;
    }

    si.hStdOutput = hWritePipe;
    si.hStdError = hWritePipe;

    if (!CreateProcess(NULL, (LPWSTR)command.c_str(), NULL, NULL, TRUE, 0, NULL, NULL, &si, &pi))
    {
        Log(L"启动 FRP 客户端失败");
        CloseHandle(hReadPipe);
        CloseHandle(hWritePipe);
        goto cleanup;
    }

    hProcess = pi.hProcess;
    CloseHandle(hWritePipe);

    // 读取输出
    char buffer[4096];
    DWORD bytesRead;
    while (isRunning && ReadFile(hReadPipe, buffer, sizeof(buffer) - 1, &bytesRead, NULL) && bytesRead > 0)
    {
        buffer[bytesRead] = '\0';
        std::string output(buffer);
        std::wstring wideOutput(output.begin(), output.end());
        Log(wideOutput);
    }

    // 等待进程结束
    WaitForSingleObject(pi.hProcess, INFINITE);
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    CloseHandle(hReadPipe);

cleanup:
    isRunning = false;
    SetWindowText(hStatusLabel, L"已停止");
    EnableWindow(hStartBtn, TRUE);
    EnableWindow(hStopBtn, FALSE);
    Log(L"FRP 客户端已停止");
    hProcess = NULL;
    hThread = NULL;
    return 0;
}

// 停止客户端
void StopClient()
{
    if (!isRunning || hProcess == NULL)
    {
        MessageBox(hMainWnd, L"客户端未运行", L"提示", MB_ICONINFORMATION);
        return;
    }

    if (MessageBox(hMainWnd, L"确定要停止客户端吗？", L"确认", MB_YESNO | MB_ICONQUESTION) == IDYES)
    {
        Log(L"正在停止 FRP 客户端...");
        isRunning = false;

        if (hProcess != NULL)
        {
            TerminateProcess(hProcess, 0);
            WaitForSingleObject(hProcess, 5000);
            CloseHandle(hProcess);
            hProcess = NULL;
        }

        if (hThread != NULL)
        {
            WaitForSingleObject(hThread, 5000);
            CloseHandle(hThread);
            hThread = NULL;
        }

        SetWindowText(hStatusLabel, L"已停止");
        EnableWindow(hStartBtn, TRUE);
        EnableWindow(hStopBtn, FALSE);
        Log(L"FRP 客户端已停止");
    }
}

// 添加日志
void Log(const std::wstring& message)
{
    int length = GetWindowTextLength(hLogEdit);
    SendMessage(hLogEdit, EM_SETSEL, length, length);
    SendMessage(hLogEdit, EM_REPLACESEL, FALSE, (LPARAM)message.c_str());
    SendMessage(hLogEdit, EM_REPLACESEL, FALSE, (LPARAM)L"\r\n");
    SendMessage(hLogEdit, EM_SCROLLCARET, 0, 0);
}

// 创建示例配置
void CreateSampleConfig()
{
    wchar_t currentDir[MAX_PATH];
    GetCurrentDirectory(MAX_PATH, currentDir);
    std::wstring baseDir = currentDir;

    // TOML 格式示例
    std::wstring tomlPath = baseDir + L"\\frpc.example.toml";
    std::ofstream tomlFile(tomlPath.c_str());
    if (tomlFile.is_open())
    {
        tomlFile << "# FRP 客户端配置示例 (TOML 格式)\n";
        tomlFile << "# 将此文件重命名为 frpc.toml 并修改以下配置\n\n";
        tomlFile << "serverAddr = \"127.0.0.1\"\n";
        tomlFile << "serverPort = 7001\n\n";
        tomlFile << "# 认证令牌（必须与服务端一致）\n";
        tomlFile << "auth.token = \"REPLACE_ME\"\n\n";
        tomlFile << "# SSH 隧道示例\n";
        tomlFile << "[[proxies]]\n";
        tomlFile << "name = \"ssh\"\n";
        tomlFile << "type = \"tcp\"\n";
        tomlFile << "localIP = \"127.0.0.1\"\n";
        tomlFile << "localPort = 22\n";
        tomlFile << "remotePort = 6000\n";
        tomlFile << "transport.useEncryption = false\n";
        tomlFile.close();
    }

    // INI 格式示例
    std::wstring iniPath = baseDir + L"\\frpc.example.ini";
    std::ofstream iniFile(iniPath.c_str());
    if (iniFile.is_open())
    {
        iniFile << "# FRP 客户端配置示例 (INI 格式)\n";
        iniFile << "# 将此文件重命名为 frpc.ini 并修改以下配置\n\n";
        iniFile << "[common]\n";
        iniFile << "server_addr = 127.0.0.1\n";
        iniFile << "server_port = 7001\n";
        iniFile << "token = REPLACE_ME\n";
        iniFile << "tls_enable = false\n\n";
        iniFile << "# SSH 隧道示例\n";
        iniFile << "[ssh]\n";
        iniFile << "type = tcp\n";
        iniFile << "local_ip = 127.0.0.1\n";
        iniFile << "local_port = 22\n";
        iniFile << "remote_port = 6000\n";
        iniFile << "use_encryption = false\n";
        iniFile.close();
    }

    MessageBox(hMainWnd, L"已创建示例配置文件：\n- frpc.example.toml\n- frpc.example.ini", L"成功", MB_ICONINFORMATION);
}

// 初始化托盘图标
void InitTrayIcon(HWND hWnd)
{
    ZeroMemory(&nid, sizeof(NOTIFYICONDATA));
    nid.cbSize = sizeof(NOTIFYICONDATA);
    nid.hWnd = hWnd;
    nid.uID = 1;
    nid.uFlags = NIF_ICON | NIF_TIP | NIF_MESSAGE;
    nid.uCallbackMessage = WM_NOTIFYICONMSG;
    nid.hIcon = LoadIcon(hInst, IDI_APPLICATION);
    wcscpy_s(nid.szTip, L"FRP 客户端");
    Shell_NotifyIcon(NIM_ADD, &nid);
}

// 显示托盘图标
void ShowTrayIcon()
{
    Shell_NotifyIcon(NIM_ADD, &nid);
}

// 隐藏托盘图标
void HideTrayIcon()
{
    Shell_NotifyIcon(NIM_DELETE, &nid);
}

// 显示上下文菜单
void ShowContextMenu(HWND hWnd)
{
    POINT pt;
    GetCursorPos(&pt);
    
    HMENU hMenu = CreatePopupMenu();
    if (hMenu)
    {
        AppendMenu(hMenu, MF_STRING, 1001, L"显示窗口");
        if (isRunning)
        {
            AppendMenu(hMenu, MF_STRING, 1002, L"停止客户端");
        }
        else
        {
            AppendMenu(hMenu, MF_STRING, 1003, L"启动客户端");
        }
        AppendMenu(hMenu, MF_SEPARATOR, 0, NULL);
        // 检查当前是否设置了自动启动
        bool isAutoStart = SetAutoStart(false); // 传入false只是检查状态
        if (isAutoStart)
        {
            AppendMenu(hMenu, MF_STRING, 1005, L"取消自动启动");
        }
        else
        {
            AppendMenu(hMenu, MF_STRING, 1006, L"设置自动启动");
        }
        AppendMenu(hMenu, MF_SEPARATOR, 0, NULL);
        AppendMenu(hMenu, MF_STRING, 1004, L"退出");
        
        SetForegroundWindow(hWnd);
        TrackPopupMenu(hMenu, TPM_BOTTOMALIGN | TPM_RIGHTALIGN, pt.x, pt.y, 0, hWnd, NULL);
        DestroyMenu(hMenu);
    }
}

// 设置自动启动
bool SetAutoStart(bool enable)
{
    HKEY hKey;
    const wchar_t* subKey = L"Software\\Microsoft\\Windows\\CurrentVersion\\Run";
    const wchar_t* valueName = L"FRPClient";
    
    if (enable)
    {
        // 获取当前可执行文件路径
        wchar_t exePath[MAX_PATH];
        GetModuleFileName(NULL, exePath, MAX_PATH);
        
        // 打开注册表
        if (RegCreateKeyEx(HKEY_CURRENT_USER, subKey, 0, NULL, REG_OPTION_NON_VOLATILE, KEY_SET_VALUE, NULL, &hKey, NULL) == ERROR_SUCCESS)
        {
            // 设置值
            if (RegSetValueEx(hKey, valueName, 0, REG_SZ, (const BYTE*)exePath, (wcslen(exePath) + 1) * sizeof(wchar_t)) == ERROR_SUCCESS)
            {
                RegCloseKey(hKey);
                return true;
            }
            RegCloseKey(hKey);
        }
        return false;
    }
    else
    {
        // 检查是否存在自动启动项
        if (RegOpenKeyEx(HKEY_CURRENT_USER, subKey, 0, KEY_QUERY_VALUE, &hKey) == ERROR_SUCCESS)
        {
            DWORD type, size;
            if (RegQueryValueEx(hKey, valueName, NULL, &type, NULL, &size) == ERROR_SUCCESS)
            {
                RegCloseKey(hKey);
                return true;
            }
            RegCloseKey(hKey);
        }
        return false;
    }
}

// 取消自动启动
bool UnsetAutoStart()
{
    HKEY hKey;
    const wchar_t* subKey = L"Software\\Microsoft\\Windows\\CurrentVersion\\Run";
    const wchar_t* valueName = L"FRPClient";
    
    if (RegOpenKeyEx(HKEY_CURRENT_USER, subKey, 0, KEY_SET_VALUE, &hKey) == ERROR_SUCCESS)
    {
        if (RegDeleteValue(hKey, valueName) == ERROR_SUCCESS)
        {
            RegCloseKey(hKey);
            return true;
        }
        RegCloseKey(hKey);
    }
    return false;
}
