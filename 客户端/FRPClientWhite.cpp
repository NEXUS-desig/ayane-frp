/**
 * FRP Client White - 精致纯白界面FRP客户端
 * 功能特性：
 * - 纯白精致UI界面
 * - 透明窗口效果
 * - 立体感设计（阴影、圆角）
 * - 系统托盘支持
 * - 自动启动管理
 * - 实时彩色日志显示
 */

#include <windows.h>
#include <commctrl.h>
#include <dwmapi.h>
#include <gdiplus.h>
#include <string>
#include <vector>
#include <fstream>
#include <sstream>
#include <atomic>
#include <mutex>

#pragma comment(linker, "/manifestdependency:type='win32' name='Microsoft.Windows.Common-Controls' version='6.0.0.0' processorArchitecture='*' publicKeyToken='6595b64144ccf1df' language='*'")
#pragma comment(lib, "comctl32.lib")
#pragma comment(lib, "shell32.lib")
#pragma comment(lib, "gdiplus.lib")
#pragma comment(lib, "dwmapi.lib")

using namespace Gdiplus;

// 自定义消息
#define WM_NOTIFYICONMSG    (WM_USER + 1)
#define WM_UPDATE_LOG       (WM_USER + 2)
#define WM_UPDATE_STATUS    (WM_USER + 3)

// 控件ID
#define IDC_CONFIG_COMBO    1001
#define IDC_START_BTN       1002
#define IDC_STOP_BTN        1003
#define IDC_REFRESH_BTN     1004
#define IDC_BROWSE_BTN      1005
#define IDC_CREATE_BTN      1006
#define IDC_LOG_EDIT        1007
#define IDC_STATUS_LABEL    1008
#define IDC_AUTO_START_CHK  1009
#define IDC_MIN_TRAY_CHK    1010
#define IDC_CLEAR_LOG_BTN   1011
#define IDC_ABOUT_BTN       1012

// 托盘菜单ID
#define ID_TRAY_SHOW        2001
#define ID_TRAY_START       2002
#define ID_TRAY_STOP        2003
#define ID_TRAY_EXIT        2004

// 颜色定义 - 纯白主题
#define COLOR_WHITE         RGB(255, 255, 255)
#define COLOR_LIGHT_GRAY    RGB(248, 249, 250)
#define COLOR_BORDER        RGB(228, 231, 235)
#define COLOR_TEXT_DARK     RGB(48, 49, 51)
#define COLOR_TEXT_GRAY     RGB(96, 98, 102)
#define COLOR_PRIMARY       RGB(64, 158, 255)
#define COLOR_PRIMARY_LIGHT RGB(102, 177, 255)
#define COLOR_SUCCESS       RGB(103, 194, 58)
#define COLOR_ERROR         RGB(245, 108, 108)
#define COLOR_WARNING       RGB(230, 162, 60)

// 全局变量
HINSTANCE g_hInst;
HWND g_hMainWnd;
HWND g_hConfigCombo;
HWND g_hStartBtn;
HWND g_hStopBtn;
HWND g_hLogEdit;
HWND g_hStatusLabel;
HWND g_hAutoStartChk;
HWND g_hMinTrayChk;

HANDLE g_hProcess = NULL;
HANDLE g_hLogThread = NULL;
std::atomic<bool> g_isRunning{false};
std::atomic<bool> g_shouldStop{false};
std::vector<std::wstring> g_configFiles;
std::wstring g_currentConfig;
NOTIFYICONDATA g_nid;
bool g_isMinimizedToTray = false;
std::mutex g_logMutex;

// GDI+ 相关
GdiplusStartupInput g_gdiplusStartupInput;
ULONG_PTR g_gdiplusToken;

// 配置结构
struct AppConfig {
    bool autoStart = false;
    bool minToTray = true;
    std::wstring lastConfig;
};
AppConfig g_appConfig;

// 按钮悬停状态
struct ButtonState {
    bool hover = false;
    bool pressed = false;
};
ButtonState g_btnStates[20];

// 函数声明
LRESULT CALLBACK WndProc(HWND, UINT, WPARAM, LPARAM);
LRESULT CALLBACK ButtonProc(HWND, UINT, WPARAM, LPARAM, UINT_PTR, DWORD_PTR);
void CreateModernUI(HWND hWnd);
void UpdateConfigList();
void StartClient();
void StopClient();
void LogMessage(const std::wstring& message, COLORREF color = COLOR_TEXT_DARK);
void CreateSampleConfig();
void LoadAppConfig();
void SaveAppConfig();
void InitTrayIcon(HWND hWnd);
void ShowTrayMenu(HWND hWnd);
void MinimizeToTray();
void RestoreFromTray();
DWORD WINAPI LogReaderThread(LPVOID lpParam);
bool SetAutoStart(bool enable);
bool IsAutoStartEnabled();
std::wstring GetConfigPath(const std::wstring& configName);
bool FileExists(const std::wstring& path);

// 绘制相关函数
void DrawRoundRect(HDC hdc, RECT rect, int radius, COLORREF strokeColor, COLORREF fillColor, int strokeWidth = 1);
void DrawShadow(HDC hdc, RECT rect, int radius);
void DrawButton(HDC hdc, RECT rect, bool hover, bool pressed, bool enabled, const wchar_t* text, bool isPrimary = false);
void DrawGroupBox(HDC hdc, RECT rect, const wchar_t* text);
HFONT CreateModernFont(int size, bool bold = false);
void EnableBlurBehind(HWND hWnd);

// 主函数
int WINAPI WinMain(HINSTANCE hInstance, HINSTANCE hPrevInstance, LPSTR lpCmdLine, int nCmdShow)
{
    g_hInst = hInstance;
    
    // 初始化 GDI+
    GdiplusStartup(&g_gdiplusToken, &g_gdiplusStartupInput, NULL);
    
    // 初始化 Common Controls
    INITCOMMONCONTROLSEX iccex;
    iccex.dwSize = sizeof(INITCOMMONCONTROLSEX);
    iccex.dwICC = ICC_STANDARD_CLASSES | ICC_WIN95_CLASSES;
    InitCommonControlsEx(&iccex);
    
    // 注册窗口类
    WNDCLASSEX wcex = {0};
    wcex.cbSize = sizeof(WNDCLASSEX);
    wcex.style = CS_HREDRAW | CS_VREDRAW;
    wcex.lpfnWndProc = WndProc;
    wcex.cbClsExtra = 0;
    wcex.cbWndExtra = 0;
    wcex.hInstance = hInstance;
    wcex.hIcon = LoadIcon(hInstance, IDI_APPLICATION);
    wcex.hCursor = LoadCursor(NULL, IDC_ARROW);
    wcex.hbrBackground = (HBRUSH)GetStockObject(WHITE_BRUSH);
    wcex.lpszMenuName = NULL;
    wcex.lpszClassName = L"FRPClientWhite";
    wcex.hIconSm = LoadIcon(wcex.hInstance, IDI_APPLICATION);
    
    if (!RegisterClassEx(&wcex)) {
        MessageBox(NULL, L"注册窗口类失败", L"错误", MB_ICONERROR);
        GdiplusShutdown(g_gdiplusToken);
        return 1;
    }
    
    // 加载应用配置
    LoadAppConfig();
    
    // 创建主窗口
    g_hMainWnd = CreateWindowEx(
        WS_EX_COMPOSITED | WS_EX_LAYERED,
        L"FRPClientWhite",
        L"FRP Client",
        WS_OVERLAPPEDWINDOW & ~WS_THICKFRAME & ~WS_MAXIMIZEBOX,
        CW_USEDEFAULT, CW_USEDEFAULT, 720, 580,
        NULL, NULL, hInstance, NULL
    );
    
    if (!g_hMainWnd) {
        MessageBox(NULL, L"创建窗口失败", L"错误", MB_ICONERROR);
        GdiplusShutdown(g_gdiplusToken);
        return 1;
    }
    
    // 设置窗口透明度
    SetLayeredWindowAttributes(g_hMainWnd, 0, 255, LWA_ALPHA);
    
    // 启用窗口阴影
    EnableBlurBehind(g_hMainWnd);
    
    // 显示窗口
    ShowWindow(g_hMainWnd, nCmdShow);
    UpdateWindow(g_hMainWnd);
    
    // 消息循环
    MSG msg;
    while (GetMessage(&msg, NULL, 0, 0)) {
        TranslateMessage(&msg);
        DispatchMessage(&msg);
    }
    
    GdiplusShutdown(g_gdiplusToken);
    return (int)msg.wParam;
}

// 启用窗口阴影效果
void EnableBlurBehind(HWND hWnd)
{
    MARGINS margins = { -1 };
    DwmExtendFrameIntoClientArea(hWnd, &margins);
}

// 窗口过程
LRESULT CALLBACK WndProc(HWND hWnd, UINT message, WPARAM wParam, LPARAM lParam)
{
    switch (message) {
    case WM_CREATE:
        CreateModernUI(hWnd);
        UpdateConfigList();
        InitTrayIcon(hWnd);
        
        // 如果有上次使用的配置，选中它
        if (!g_appConfig.lastConfig.empty()) {
            for (size_t i = 0; i < g_configFiles.size(); i++) {
                if (g_configFiles[i] == g_appConfig.lastConfig) {
                    SendMessage(g_hConfigCombo, CB_SETCURSEL, (WPARAM)i, 0);
                    g_currentConfig = g_appConfig.lastConfig;
                    break;
                }
            }
        }
        break;
        
    case WM_PAINT: {
        PAINTSTRUCT ps;
        HDC hdc = BeginPaint(hWnd, &ps);
        
        // 绘制白色背景
        RECT rect;
        GetClientRect(hWnd, &rect);
        HBRUSH hBrush = CreateSolidBrush(COLOR_WHITE);
        FillRect(hdc, &rect, hBrush);
        DeleteObject(hBrush);
        
        // 绘制边框阴影效果
        RECT shadowRect = {rect.left + 10, rect.top + 10, rect.right - 10, rect.bottom - 10};
        DrawShadow(hdc, shadowRect, 15);
        
        EndPaint(hWnd, &ps);
        break;
    }
    
    case WM_ERASEBKGND:
        return 1;
        
    case WM_SIZE:
        if (wParam == SIZE_MINIMIZED && g_appConfig.minToTray) {
            MinimizeToTray();
            return 0;
        }
        break;
        
    case WM_SYSCOMMAND:
        if (wParam == SC_MINIMIZE && g_appConfig.minToTray) {
            MinimizeToTray();
            return 0;
        }
        break;
        
    case WM_CLOSE:
        if (g_isRunning) {
            if (MessageBox(hWnd, L"FRP客户端正在运行，确定要退出吗？", L"确认退出", 
                MB_YESNO | MB_ICONQUESTION) == IDYES) {
                StopClient();
                Shell_NotifyIcon(NIM_DELETE, &g_nid);
                DestroyWindow(hWnd);
            }
        } else {
            Shell_NotifyIcon(NIM_DELETE, &g_nid);
            DestroyWindow(hWnd);
        }
        return 0;
        
    case WM_DESTROY:
        if (g_isRunning) {
            StopClient();
        }
        SaveAppConfig();
        Shell_NotifyIcon(NIM_DELETE, &g_nid);
        PostQuitMessage(0);
        break;
        
    case WM_NOTIFYICONMSG:
        switch (lParam) {
        case WM_LBUTTONDBLCLK:
            RestoreFromTray();
            break;
        case WM_RBUTTONDOWN:
            ShowTrayMenu(hWnd);
            break;
        }
        break;
        
    case WM_UPDATE_LOG: {
        std::wstring* msg = (std::wstring*)lParam;
        if (msg) {
            LogMessage(*msg, (COLORREF)wParam);
            delete msg;
        }
        break;
    }
    
    case WM_UPDATE_STATUS:
        SetWindowText(g_hStatusLabel, (LPCWSTR)lParam);
        break;
        
    case WM_CTLCOLORSTATIC: {
        HDC hdcStatic = (HDC)wParam;
        SetTextColor(hdcStatic, COLOR_TEXT_DARK);
        SetBkColor(hdcStatic, COLOR_WHITE);
        return (LRESULT)GetStockObject(WHITE_BRUSH);
    }
    
    case WM_CTLCOLORBTN: {
        HDC hdcBtn = (HDC)wParam;
        SetTextColor(hdcBtn, COLOR_WHITE);
        SetBkColor(hdcBtn, COLOR_PRIMARY);
        return (LRESULT)GetStockObject(WHITE_BRUSH);
    }
    
    case WM_CTLCOLOREDIT: {
        HDC hdcEdit = (HDC)wParam;
        SetTextColor(hdcEdit, COLOR_TEXT_DARK);
        SetBkColor(hdcEdit, COLOR_LIGHT_GRAY);
        return (LRESULT)CreateSolidBrush(COLOR_LIGHT_GRAY);
    }
    
    case WM_DRAWITEM: {
        LPDRAWITEMSTRUCT lpdis = (LPDRAWITEMSTRUCT)lParam;
        if (lpdis->CtlType == ODT_BUTTON) {
            int btnId = lpdis->CtlID - 1000;
            bool hover = (lpdis->itemState & ODS_HOTLIGHT);
            bool pressed = (lpdis->itemState & ODS_SELECTED);
            bool enabled = !(lpdis->itemState & ODS_DISABLED);
            
            wchar_t text[256];
            GetWindowText(lpdis->hwndItem, text, 256);
            
            bool isPrimary = (lpdis->CtlID == IDC_START_BTN);
            DrawButton(lpdis->hDC, lpdis->rcItem, hover, pressed, enabled, text, isPrimary);
            return TRUE;
        }
        break;
    }
    
    case WM_COMMAND:
        switch (LOWORD(wParam)) {
        case IDC_START_BTN:
            StartClient();
            break;
        case IDC_STOP_BTN:
            StopClient();
            break;
        case IDC_REFRESH_BTN:
            UpdateConfigList();
            LogMessage(L"配置文件列表已刷新", COLOR_SUCCESS);
            break;
        case IDC_BROWSE_BTN: {
            OPENFILENAME ofn = {0};
            TCHAR szFile[MAX_PATH] = {0};
            ofn.lStructSize = sizeof(ofn);
            ofn.hwndOwner = hWnd;
            ofn.lpstrFile = szFile;
            ofn.nMaxFile = MAX_PATH;
            ofn.lpstrFilter = L"配置文件 (*.toml;*.ini)\0*.toml;*.ini\0TOML (*.toml)\0*.toml\0INI (*.ini)\0*.ini\0所有文件 (*.*)\0*.*\0";
            ofn.nFilterIndex = 1;
            ofn.Flags = OFN_PATHMUSTEXIST | OFN_FILEMUSTEXIST;
            
            if (GetOpenFileName(&ofn)) {
                std::wstring filePath = szFile;
                size_t pos = filePath.find_last_of(L"\\/");
                if (pos != std::wstring::npos) {
                    std::wstring fileName = filePath.substr(pos + 1);
                    bool exists = false;
                    for (size_t i = 0; i < g_configFiles.size(); i++) {
                        if (g_configFiles[i] == fileName) {
                            SendMessage(g_hConfigCombo, CB_SETCURSEL, (WPARAM)i, 0);
                            exists = true;
                            break;
                        }
                    }
                    if (!exists) {
                        int idx = (int)SendMessage(g_hConfigCombo, CB_ADDSTRING, 0, (LPARAM)fileName.c_str());
                        SendMessage(g_hConfigCombo, CB_SETCURSEL, idx, 0);
                        g_configFiles.push_back(fileName);
                    }
                    g_currentConfig = fileName;
                    g_appConfig.lastConfig = fileName;
                }
            }
            break;
        }
        case IDC_CREATE_BTN:
            CreateSampleConfig();
            break;
        case IDC_CLEAR_LOG_BTN:
            SetWindowText(g_hLogEdit, L"");
            break;
        case IDC_CONFIG_COMBO:
            if (HIWORD(wParam) == CBN_SELCHANGE) {
                int idx = (int)SendMessage(g_hConfigCombo, CB_GETCURSEL, 0, 0);
                if (idx >= 0 && idx < (int)g_configFiles.size()) {
                    g_currentConfig = g_configFiles[idx];
                    g_appConfig.lastConfig = g_currentConfig;
                }
            }
            break;
        case IDC_AUTO_START_CHK:
            g_appConfig.autoStart = (SendMessage((HWND)lParam, BM_GETCHECK, 0, 0) == BST_CHECKED);
            if (SetAutoStart(g_appConfig.autoStart)) {
                LogMessage(g_appConfig.autoStart ? L"已设置开机自动启动" : L"已取消开机自动启动", COLOR_SUCCESS);
            } else {
                LogMessage(L"设置自动启动失败", COLOR_ERROR);
            }
            break;
        case IDC_MIN_TRAY_CHK:
            g_appConfig.minToTray = (SendMessage((HWND)lParam, BM_GETCHECK, 0, 0) == BST_CHECKED);
            break;
        case IDC_ABOUT_BTN:
            MessageBox(hWnd, L"FRP Client White v1.0\n\n精致纯白界面FRP客户端\n支持系统托盘、自动启动等功能\n\n作者: Cloud FRP Team", 
                L"关于", MB_OK | MB_ICONINFORMATION);
            break;
        case ID_TRAY_SHOW:
            RestoreFromTray();
            break;
        case ID_TRAY_START:
            StartClient();
            break;
        case ID_TRAY_STOP:
            StopClient();
            break;
        case ID_TRAY_EXIT:
            if (g_isRunning) {
                if (MessageBox(hWnd, L"FRP客户端正在运行，确定要退出吗？", L"确认退出", 
                    MB_YESNO | MB_ICONQUESTION) == IDYES) {
                    StopClient();
                    PostQuitMessage(0);
                }
            } else {
                PostQuitMessage(0);
            }
            break;
        }
        break;
        
    default:
        return DefWindowProc(hWnd, message, wParam, lParam);
    }
    return 0;
}

// 绘制圆角矩形
void DrawRoundRect(HDC hdc, RECT rect, int radius, COLORREF strokeColor, COLORREF fillColor, int strokeWidth)
{
    Graphics graphics(hdc);
    graphics.SetSmoothingMode(SmoothingModeAntiAlias);
    
    // 填充
    SolidBrush fillBrush(fillColor);
    GraphicsPath fillPath;
    fillPath.AddArc(rect.left, rect.top, radius * 2, radius * 2, 180, 90);
    fillPath.AddArc(rect.right - radius * 2, rect.top, radius * 2, radius * 2, 270, 90);
    fillPath.AddArc(rect.right - radius * 2, rect.bottom - radius * 2, radius * 2, radius * 2, 0, 90);
    fillPath.AddArc(rect.left, rect.bottom - radius * 2, radius * 2, radius * 2, 90, 90);
    fillPath.CloseFigure();
    graphics.FillPath(&fillBrush, &fillPath);
    
    // 描边
    Pen strokePen(strokeColor, strokeWidth);
    GraphicsPath strokePath;
    strokePath.AddArc(rect.left + strokeWidth/2, rect.top + strokeWidth/2, 
                      radius * 2 - strokeWidth, radius * 2 - strokeWidth, 180, 90);
    strokePath.AddArc(rect.right - radius * 2 - strokeWidth/2, rect.top + strokeWidth/2, 
                      radius * 2 - strokeWidth, radius * 2 - strokeWidth, 270, 90);
    strokePath.AddArc(rect.right - radius * 2 - strokeWidth/2, rect.bottom - radius * 2 - strokeWidth/2, 
                      radius * 2 - strokeWidth, radius * 2 - strokeWidth, 0, 90);
    strokePath.AddArc(rect.left + strokeWidth/2, rect.bottom - radius * 2 - strokeWidth/2, 
                      radius * 2 - strokeWidth, radius * 2 - strokeWidth, 90, 90);
    strokePath.CloseFigure();
    graphics.DrawPath(&strokePen, &strokePath);
}

// 绘制阴影
void DrawShadow(HDC hdc, RECT rect, int radius)
{
    Graphics graphics(hdc);
    graphics.SetSmoothingMode(SmoothingModeAntiAlias);
    
    // 创建阴影效果
    for (int i = 10; i >= 1; i--) {
        int alpha = (int)(20 * (1.0 - i / 10.0));
        Color shadowColor(alpha, 0, 0, 0);
        SolidBrush shadowBrush(shadowColor);
        
        Rect shadowRect(rect.left - i, rect.top - i, 
                       rect.right - rect.left + i * 2, 
                       rect.bottom - rect.top + i * 2);
        
        GraphicsPath path;
        path.AddArc(shadowRect.X, shadowRect.Y, radius * 2, radius * 2, 180, 90);
        path.AddArc(shadowRect.X + shadowRect.Width - radius * 2, shadowRect.Y, 
                   radius * 2, radius * 2, 270, 90);
        path.AddArc(shadowRect.X + shadowRect.Width - radius * 2, 
                   shadowRect.Y + shadowRect.Height - radius * 2, 
                   radius * 2, radius * 2, 0, 90);
        path.AddArc(shadowRect.X, shadowRect.Y + shadowRect.Height - radius * 2, 
                   radius * 2, radius * 2, 90, 90);
        path.CloseFigure();
        
        graphics.FillPath(&shadowBrush, &path);
    }
}

// 绘制按钮
void DrawButton(HDC hdc, RECT rect, bool hover, bool pressed, bool enabled, const wchar_t* text, bool isPrimary)
{
    Graphics graphics(hdc);
    graphics.SetSmoothingMode(SmoothingModeAntiAlias);
    
    COLORREF fillColor, strokeColor, textColor;
    
    if (!enabled) {
        fillColor = RGB(200, 200, 200);
        strokeColor = RGB(180, 180, 180);
        textColor = RGB(150, 150, 150);
    } else if (isPrimary) {
        if (pressed) {
            fillColor = RGB(45, 140, 240);
            strokeColor = RGB(35, 120, 220);
        } else if (hover) {
            fillColor = RGB(80, 170, 255);
            strokeColor = RGB(64, 158, 255);
        } else {
            fillColor = COLOR_PRIMARY;
            strokeColor = RGB(44, 128, 235);
        }
        textColor = COLOR_WHITE;
    } else {
        if (pressed) {
            fillColor = RGB(230, 230, 230);
            strokeColor = RGB(200, 200, 200);
        } else if (hover) {
            fillColor = RGB(245, 245, 245);
            strokeColor = COLOR_PRIMARY;
        } else {
            fillColor = COLOR_WHITE;
            strokeColor = COLOR_BORDER;
        }
        textColor = COLOR_TEXT_DARK;
    }
    
    // 绘制按钮背景
    int radius = 6;
    DrawRoundRect(hdc, rect, radius, strokeColor, fillColor, 1);
    
    // 绘制文字
    SetBkMode(hdc, TRANSPARENT);
    SetTextColor(hdc, textColor);
    HFONT hFont = CreateModernFont(9, true);
    HFONT hOldFont = (HFONT)SelectObject(hdc, hFont);
    
    DrawText(hdc, text, -1, &rect, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
    
    SelectObject(hdc, hOldFont);
    DeleteObject(hFont);
}

// 绘制分组框
void DrawGroupBox(HDC hdc, RECT rect, const wchar_t* text)
{
    Graphics graphics(hdc);
    graphics.SetSmoothingMode(SmoothingModeAntiAlias);
    
    // 绘制背景
    DrawRoundRect(hdc, rect, 10, COLOR_BORDER, COLOR_WHITE, 1);
    
    // 绘制标题
    SetBkMode(hdc, TRANSPARENT);
    SetTextColor(hdc, COLOR_TEXT_DARK);
    HFONT hFont = CreateModernFont(9, true);
    HFONT hOldFont = (HFONT)SelectObject(hdc, hFont);
    
    RECT textRect = {rect.left + 15, rect.top + 8, rect.right - 15, rect.top + 28};
    DrawText(hdc, text, -1, &textRect, DT_LEFT | DT_VCENTER | DT_SINGLELINE);
    
    SelectObject(hdc, hOldFont);
    DeleteObject(hFont);
}

// 创建现代字体
HFONT CreateModernFont(int size, bool bold)
{
    return CreateFont(
        -MulDiv(size, GetDeviceCaps(GetDC(NULL), LOGPIXELSY), 72),
        0, 0, 0, bold ? FW_BOLD : FW_NORMAL,
        FALSE, FALSE, FALSE,
        DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS,
        CLEARTYPE_QUALITY, DEFAULT_PITCH | FF_SWISS,
        L"Microsoft YaHei UI"
    );
}

// 创建现代化UI
void CreateModernUI(HWND hWnd)
{
    HFONT hFont = CreateModernFont(9);
    HFONT hFontBold = CreateModernFont(9, true);
    HFONT hFontTitle = CreateModernFont(14, true);
    
    // 标题区域
    HWND hTitle = CreateWindow(L"Static", L"FRP Client",
        WS_CHILD | WS_VISIBLE | SS_CENTER,
        0, 20, 720, 35, hWnd, NULL, g_hInst, NULL);
    SendMessage(hTitle, WM_SETFONT, (WPARAM)hFontTitle, TRUE);
    
    // 配置文件区域
    HWND hConfigGroup = CreateWindow(L"Static", L"配置文件管理",
        WS_CHILD | WS_VISIBLE | SS_LEFT,
        20, 65, 680, 85, hWnd, NULL, g_hInst, NULL);
    SendMessage(hConfigGroup, WM_SETFONT, (WPARAM)hFontBold, TRUE);
    
    // 配置文件下拉框
    g_hConfigCombo = CreateWindow(L"ComboBox", NULL,
        WS_CHILD | WS_VISIBLE | CBS_DROPDOWNLIST | WS_VSCROLL,
        40, 95, 380, 200, hWnd, (HMENU)IDC_CONFIG_COMBO, g_hInst, NULL);
    SendMessage(g_hConfigCombo, WM_SETFONT, (WPARAM)hFont, TRUE);
    
    // 配置文件按钮
    int btnX = 430;
    CreateWindow(L"Button", L"刷新",
        WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON,
        btnX, 95, 70, 28, hWnd, (HMENU)IDC_REFRESH_BTN, g_hInst, NULL);
    CreateWindow(L"Button", L"浏览",
        WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON,
        btnX + 80, 95, 70, 28, hWnd, (HMENU)IDC_BROWSE_BTN, g_hInst, NULL);
    CreateWindow(L"Button", L"创建示例",
        WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON,
        btnX + 160, 95, 90, 28, hWnd, (HMENU)IDC_CREATE_BTN, g_hInst, NULL);
    
    // 控制按钮区域
    HWND hControlGroup = CreateWindow(L"Static", L"控制面板",
        WS_CHILD | WS_VISIBLE | SS_LEFT,
        20, 165, 680, 70, hWnd, NULL, g_hInst, NULL);
    SendMessage(hControlGroup, WM_SETFONT, (WPARAM)hFontBold, TRUE);
    
    g_hStartBtn = CreateWindow(L"Button", L"▶ 启动服务",
        WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON,
        40, 195, 120, 32, hWnd, (HMENU)IDC_START_BTN, g_hInst, NULL);
    SendMessage(g_hStartBtn, WM_SETFONT, (WPARAM)hFontBold, TRUE);
    
    g_hStopBtn = CreateWindow(L"Button", L"⏹ 停止服务",
        WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON | WS_DISABLED,
        170, 195, 120, 32, hWnd, (HMENU)IDC_STOP_BTN, g_hInst, NULL);
    SendMessage(g_hStopBtn, WM_SETFONT, (WPARAM)hFontBold, TRUE);
    
    // 设置选项
    g_hAutoStartChk = CreateWindow(L"Button", L"开机自动启动",
        WS_CHILD | WS_VISIBLE | BS_AUTOCHECKBOX,
        310, 200, 120, 20, hWnd, (HMENU)IDC_AUTO_START_CHK, g_hInst, NULL);
    SendMessage(g_hAutoStartChk, BM_SETCHECK, IsAutoStartEnabled() ? BST_CHECKED : BST_UNCHECKED, 0);
    
    g_hMinTrayChk = CreateWindow(L"Button", L"最小化到托盘",
        WS_CHILD | WS_VISIBLE | BS_AUTOCHECKBOX,
        440, 200, 120, 20, hWnd, (HMENU)IDC_MIN_TRAY_CHK, g_hInst, NULL);
    SendMessage(g_hMinTrayChk, BM_SETCHECK, g_appConfig.minToTray ? BST_CHECKED : BST_UNCHECKED, 0);
    
    CreateWindow(L"Button", L"清空日志",
        WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON,
        570, 195, 70, 32, hWnd, (HMENU)IDC_CLEAR_LOG_BTN, g_hInst, NULL);
    CreateWindow(L"Button", L"关于",
        WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON,
        650, 195, 50, 32, hWnd, (HMENU)IDC_ABOUT_BTN, g_hInst, NULL);
    
    // 日志区域
    HWND hLogGroup = CreateWindow(L"Static", L"运行日志",
        WS_CHILD | WS_VISIBLE | SS_LEFT,
        20, 250, 680, 275, hWnd, NULL, g_hInst, NULL);
    SendMessage(hLogGroup, WM_SETFONT, (WPARAM)hFontBold, TRUE);
    
    // 日志编辑框
    g_hLogEdit = CreateWindowEx(WS_EX_CLIENTEDGE, L"Edit", NULL,
        WS_CHILD | WS_VISIBLE | WS_VSCROLL | ES_MULTILINE | ES_READONLY | ES_AUTOVSCROLL,
        35, 275, 650, 235, hWnd, (HMENU)IDC_LOG_EDIT, g_hInst, NULL);
    SendMessage(g_hLogEdit, WM_SETFONT, (WPARAM)CreateModernFont(8), TRUE);
    SendMessage(g_hLogEdit, EM_SETBKGNDCOLOR, 0, (LPARAM)COLOR_LIGHT_GRAY);
    
    // 状态栏
    HWND hStatusGroup = CreateWindow(L"Static", NULL,
        WS_CHILD | WS_VISIBLE | SS_ETCHEDFRAME,
        20, 535, 680, 30, hWnd, NULL, g_hInst, NULL);
    
    CreateWindow(L"Static", L"状态:",
        WS_CHILD | WS_VISIBLE | SS_LEFT,
        30, 542, 40, 20, hWnd, NULL, g_hInst, NULL);
    
    g_hStatusLabel = CreateWindow(L"Static", L"就绪",
        WS_CHILD | WS_VISIBLE | SS_LEFT,
        75, 542, 200, 20, hWnd, (HMENU)IDC_STATUS_LABEL, g_hInst, NULL);
    SendMessage(g_hStatusLabel, WM_SETFONT, (WPARAM)hFontBold, TRUE);
    
    // 设置所有控件字体
    HWND hChild = GetWindow(hWnd, GW_CHILD);
    while (hChild) {
        SendMessage(hChild, WM_SETFONT, (WPARAM)hFont, TRUE);
        hChild = GetWindow(hChild, GW_HWNDNEXT);
    }
    
    // 初始日志
    LogMessage(L"FRP Client 已启动", COLOR_SUCCESS);
    LogMessage(L"请选择配置文件并点击启动", COLOR_TEXT_GRAY);
}

// 更新配置文件列表
void UpdateConfigList()
{
    SendMessage(g_hConfigCombo, CB_RESETCONTENT, 0, 0);
    g_configFiles.clear();
    
    wchar_t currentDir[MAX_PATH];
    GetCurrentDirectory(MAX_PATH, currentDir);
    std::wstring baseDir = currentDir;
    std::wstring configDir = baseDir + L"\\configs";
    
    CreateDirectory(configDir.c_str(), NULL);
    
    WIN32_FIND_DATA findData;
    HANDLE hFind;
    
    for (const wchar_t* ext : {L"*.toml", L"*.ini"}) {
        std::wstring searchPath = baseDir + L"\\" + ext;
        hFind = FindFirstFile(searchPath.c_str(), &findData);
        if (hFind != INVALID_HANDLE_VALUE) {
            do {
                if (!(findData.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) {
                    g_configFiles.push_back(findData.cFileName);
                }
            } while (FindNextFile(hFind, &findData));
            FindClose(hFind);
        }
    }
    
    for (const wchar_t* ext : {L"*.toml", L"*.ini"}) {
        std::wstring searchPath = configDir + L"\\" + ext;
        hFind = FindFirstFile(searchPath.c_str(), &findData);
        if (hFind != INVALID_HANDLE_VALUE) {
            do {
                if (!(findData.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) {
                    g_configFiles.push_back(findData.cFileName);
                }
            } while (FindNextFile(hFind, &findData));
            FindClose(hFind);
        }
    }
    
    for (const auto& file : g_configFiles) {
        SendMessage(g_hConfigCombo, CB_ADDSTRING, 0, (LPARAM)file.c_str());
    }
    
    if (g_configFiles.empty()) {
        SendMessage(g_hConfigCombo, CB_ADDSTRING, 0, (LPARAM)L"请选择配置文件");
        SendMessage(g_hConfigCombo, CB_SETCURSEL, 0, 0);
    } else {
        SendMessage(g_hConfigCombo, CB_SETCURSEL, 0, 0);
        g_currentConfig = g_configFiles[0];
    }
}

// 获取配置文件完整路径
std::wstring GetConfigPath(const std::wstring& configName)
{
    wchar_t currentDir[MAX_PATH];
    GetCurrentDirectory(MAX_PATH, currentDir);
    std::wstring baseDir = currentDir;
    
    std::wstring path = baseDir + L"\\" + configName;
    if (FileExists(path)) {
        return path;
    }
    
    path = baseDir + L"\\configs\\" + configName;
    if (FileExists(path)) {
        return path;
    }
    
    return L"";
}

// 检查文件是否存在
bool FileExists(const std::wstring& path)
{
    DWORD attr = GetFileAttributes(path.c_str());
    return (attr != INVALID_FILE_ATTRIBUTES && !(attr & FILE_ATTRIBUTE_DIRECTORY));
}

// 启动客户端
void StartClient()
{
    if (g_isRunning) {
        LogMessage(L"客户端已经在运行中", COLOR_WARNING);
        return;
    }
    
    int idx = (int)SendMessage(g_hConfigCombo, CB_GETCURSEL, 0, 0);
    if (idx < 0 || idx >= (int)g_configFiles.size()) {
        MessageBox(g_hMainWnd, L"请先选择一个配置文件！", L"提示", MB_OK | MB_ICONWARNING);
        return;
    }
    
    std::wstring configName = g_configFiles[idx];
    std::wstring configPath = GetConfigPath(configName);
    
    if (configPath.empty()) {
        MessageBox(g_hMainWnd, L"找不到配置文件！", L"错误", MB_OK | MB_ICONERROR);
        return;
    }
    
    wchar_t currentDir[MAX_PATH];
    GetCurrentDirectory(MAX_PATH, currentDir);
    std::wstring frpcPath = std::wstring(currentDir) + L"\\frpc.exe";
    
    if (!FileExists(frpcPath)) {
        MessageBox(g_hMainWnd, L"找不到 frpc.exe！请确保它与本程序在同一目录。", 
            L"错误", MB_OK | MB_ICONERROR);
        return;
    }
    
    g_currentConfig = configName;
    g_appConfig.lastConfig = configName;
    
    LogMessage(L"正在启动 FRP 客户端...", COLOR_PRIMARY);
    LogMessage(L"配置文件: " + configName, COLOR_TEXT_GRAY);
    
    SetWindowText(g_hStatusLabel, L"启动中...");
    EnableWindow(g_hStartBtn, FALSE);
    EnableWindow(g_hStopBtn, TRUE);
    
    std::wstring cmdLine = L"\"" + frpcPath + L"\" -c \"" + configPath + L"\"";
    
    SECURITY_ATTRIBUTES sa;
    sa.nLength = sizeof(SECURITY_ATTRIBUTES);
    sa.bInheritHandle = TRUE;
    sa.lpSecurityDescriptor = NULL;
    
    HANDLE hReadPipe, hWritePipe;
    if (!CreatePipe(&hReadPipe, &hWritePipe, &sa, 0)) {
        LogMessage(L"创建管道失败", COLOR_ERROR);
        EnableWindow(g_hStartBtn, TRUE);
        EnableWindow(g_hStopBtn, FALSE);
        return;
    }
    
    STARTUPINFO si = {0};
    PROCESS_INFORMATION pi = {0};
    si.cb = sizeof(STARTUPINFO);
    si.dwFlags = STARTF_USESHOWWINDOW | STARTF_USESTDHANDLES;
    si.wShowWindow = SW_HIDE;
    si.hStdOutput = hWritePipe;
    si.hStdError = hWritePipe;
    
    if (!CreateProcess(NULL, (LPWSTR)cmdLine.c_str(), NULL, NULL, TRUE, 
        CREATE_NO_WINDOW, NULL, NULL, &si, &pi)) {
        LogMessage(L"启动进程失败", COLOR_ERROR);
        CloseHandle(hReadPipe);
        CloseHandle(hWritePipe);
        EnableWindow(g_hStartBtn, TRUE);
        EnableWindow(g_hStopBtn, FALSE);
        return;
    }
    
    g_hProcess = pi.hProcess;
    CloseHandle(pi.hThread);
    CloseHandle(hWritePipe);
    
    g_isRunning = true;
    g_shouldStop = false;
    SetWindowText(g_hStatusLabel, L"运行中");
    
    g_hLogThread = CreateThread(NULL, 0, LogReaderThread, hReadPipe, 0, NULL);
    
    LogMessage(L"FRP 客户端已启动", COLOR_SUCCESS);
}

// 日志读取线程
DWORD WINAPI LogReaderThread(LPVOID lpParam)
{
    HANDLE hReadPipe = (HANDLE)lpParam;
    char buffer[4096];
    DWORD bytesRead;
    std::string lineBuffer;
    
    while (!g_shouldStop && ReadFile(hReadPipe, buffer, sizeof(buffer) - 1, &bytesRead, NULL) && bytesRead > 0) {
        buffer[bytesRead] = '\0';
        lineBuffer += buffer;
        
        size_t pos;
        while ((pos = lineBuffer.find('\n')) != std::string::npos) {
            std::string line = lineBuffer.substr(0, pos);
            if (!line.empty() && line.back() == '\r') {
                line.pop_back();
            }
            
            int wideLen = MultiByteToWideChar(CP_UTF8, 0, line.c_str(), -1, NULL, 0);
            if (wideLen > 0) {
                std::wstring wideLine(wideLen - 1, 0);
                MultiByteToWideChar(CP_UTF8, 0, line.c_str(), -1, &wideLine[0], wideLen);
                
                COLORREF color = COLOR_TEXT_DARK;
                if (wideLine.find(L"error") != std::wstring::npos || 
                    wideLine.find(L"Error") != std::wstring::npos ||
                    wideLine.find(L"失败") != std::wstring::npos) {
                    color = COLOR_ERROR;
                } else if (wideLine.find(L"success") != std::wstring::npos || 
                           wideLine.find(L"Success") != std::wstring::npos ||
                           wideLine.find(L"成功") != std::wstring::npos ||
                           wideLine.find(L"running") != std::wstring::npos) {
                    color = COLOR_SUCCESS;
                } else if (wideLine.find(L"warn") != std::wstring::npos || 
                           wideLine.find(L"Warn") != std::wstring::npos ||
                           wideLine.find(L"警告") != std::wstring::npos) {
                    color = COLOR_WARNING;
                }
                
                std::wstring* msg = new std::wstring(wideLine);
                PostMessage(g_hMainWnd, WM_UPDATE_LOG, (WPARAM)color, (LPARAM)msg);
            }
            
            lineBuffer = lineBuffer.substr(pos + 1);
        }
    }
    
    CloseHandle(hReadPipe);
    
    if (g_isRunning) {
        g_isRunning = false;
        PostMessage(g_hMainWnd, WM_UPDATE_STATUS, 0, (LPARAM)L"已停止");
        
        std::wstring* msg = new std::wstring(L"FRP 客户端已停止");
        PostMessage(g_hMainWnd, WM_UPDATE_LOG, (WPARAM)COLOR_WARNING, (LPARAM)msg);
    }
    
    return 0;
}

// 停止客户端
void StopClient()
{
    if (!g_isRunning || !g_hProcess) {
        LogMessage(L"客户端未在运行", COLOR_WARNING);
        return;
    }
    
    LogMessage(L"正在停止 FRP 客户端...", COLOR_WARNING);
    g_shouldStop = true;
    
    if (g_hProcess) {
        TerminateProcess(g_hProcess, 0);
        WaitForSingleObject(g_hProcess, 5000);
        CloseHandle(g_hProcess);
        g_hProcess = NULL;
    }
    
    if (g_hLogThread) {
        WaitForSingleObject(g_hLogThread, 3000);
        CloseHandle(g_hLogThread);
        g_hLogThread = NULL;
    }
    
    g_isRunning = false;
    SetWindowText(g_hStatusLabel, L"已停止");
    EnableWindow(g_hStartBtn, TRUE);
    EnableWindow(g_hStopBtn, FALSE);
    
    LogMessage(L"FRP 客户端已停止", COLOR_WARNING);
}

// 添加日志消息
void LogMessage(const std::wstring& message, COLORREF color)
{
    std::lock_guard<std::mutex> lock(g_logMutex);
    
    SYSTEMTIME st;
    GetLocalTime(&st);
    wchar_t timeStr[32];
    swprintf_s(timeStr, L"[%02d:%02d:%02d] ", st.wHour, st.wMinute, st.wSecond);
    
    CHARFORMAT cf = {0};
    cf.cbSize = sizeof(CHARFORMAT);
    cf.dwMask = CFM_COLOR;
    cf.crTextColor = color;
    
    int len = GetWindowTextLength(g_hLogEdit);
    SendMessage(g_hLogEdit, EM_SETSEL, len, len);
    SendMessage(g_hLogEdit, EM_SETCHARFORMAT, SCF_SELECTION, (LPARAM)&cf);
    
    SendMessage(g_hLogEdit, EM_REPLACESEL, FALSE, (LPARAM)timeStr);
    
    len = GetWindowTextLength(g_hLogEdit);
    SendMessage(g_hLogEdit, EM_SETSEL, len, len);
    SendMessage(g_hLogEdit, EM_REPLACESEL, FALSE, (LPARAM)message.c_str());
    SendMessage(g_hLogEdit, EM_REPLACESEL, FALSE, (LPARAM)L"\r\n");
    
    SendMessage(g_hLogEdit, EM_SCROLLCARET, 0, 0);
}

// 创建示例配置
void CreateSampleConfig()
{
    wchar_t currentDir[MAX_PATH];
    GetCurrentDirectory(MAX_PATH, currentDir);
    std::wstring baseDir = currentDir;
    
    std::wstring tomlPath = baseDir + L"\\frpc.example.toml";
    std::ofstream tomlFile(tomlPath, std::ios::out | std::ios::trunc);
    if (tomlFile.is_open()) {
        tomlFile << "# FRP 客户端配置示例 (TOML格式)\n";
        tomlFile << "# 请根据实际情况修改以下配置\n\n";
        tomlFile << "serverAddr = \"chml.eu.cc\"\n";
        tomlFile << "serverPort = 7001\n\n";
        tomlFile << "auth.token = \"your_token_here\"\n\n";
        tomlFile << "[[proxies]]\n";
        tomlFile << "name = \"ssh\"\n";
        tomlFile << "type = \"tcp\"\n";
        tomlFile << "localIP = \"127.0.0.1\"\n";
        tomlFile << "localPort = 22\n";
        tomlFile << "remotePort = 6000\n";
        tomlFile.close();
    }
    
    std::wstring iniPath = baseDir + L"\\frpc.example.ini";
    std::ofstream iniFile(iniPath, std::ios::out | std::ios::trunc);
    if (iniFile.is_open()) {
        iniFile << "# FRP 客户端配置示例 (INI格式)\n\n";
        iniFile << "[common]\n";
        iniFile << "server_addr = chml.eu.cc\n";
        iniFile << "server_port = 7001\n";
        iniFile << "token = your_token_here\n\n";
        iniFile << "[ssh]\n";
        iniFile << "type = tcp\n";
        iniFile << "local_ip = 127.0.0.1\n";
        iniFile << "local_port = 22\n";
        iniFile << "remote_port = 6000\n";
        iniFile.close();
    }
    
    UpdateConfigList();
    
    MessageBox(g_hMainWnd, 
        L"已创建示例配置文件：\n\n"
        L"• frpc.example.toml (TOML格式)\n"
        L"• frpc.example.ini (INI格式)\n\n"
        L"请根据实际情况修改配置后使用。",
        L"创建成功", MB_OK | MB_ICONINFORMATION);
    
    LogMessage(L"已创建示例配置文件", COLOR_SUCCESS);
}

// 初始化托盘图标
void InitTrayIcon(HWND hWnd)
{
    ZeroMemory(&g_nid, sizeof(NOTIFYICONDATA));
    g_nid.cbSize = sizeof(NOTIFYICONDATA);
    g_nid.hWnd = hWnd;
    g_nid.uID = 1;
    g_nid.uFlags = NIF_ICON | NIF_TIP | NIF_MESSAGE;
    g_nid.uCallbackMessage = WM_NOTIFYICONMSG;
    g_nid.hIcon = LoadIcon(g_hInst, IDI_APPLICATION);
    wcscpy_s(g_nid.szTip, L"FRP Client");
    Shell_NotifyIcon(NIM_ADD, &g_nid);
}

// 显示托盘菜单
void ShowTrayMenu(HWND hWnd)
{
    POINT pt;
    GetCursorPos(&pt);
    
    HMENU hMenu = CreatePopupMenu();
    if (hMenu) {
        AppendMenu(hMenu, MF_STRING, ID_TRAY_SHOW, L"显示窗口");
        AppendMenu(hMenu, MF_SEPARATOR, 0, NULL);
        
        if (g_isRunning) {
            AppendMenu(hMenu, MF_STRING, ID_TRAY_STOP, L"停止服务");
        } else {
            AppendMenu(hMenu, MF_STRING, ID_TRAY_START, L"启动服务");
        }
        
        AppendMenu(hMenu, MF_SEPARATOR, 0, NULL);
        AppendMenu(hMenu, MF_STRING, ID_TRAY_EXIT, L"退出");
        
        SetForegroundWindow(hWnd);
        TrackPopupMenu(hMenu, TPM_BOTTOMALIGN | TPM_RIGHTALIGN, pt.x, pt.y, 0, hWnd, NULL);
        DestroyMenu(hMenu);
    }
}

// 最小化到托盘
void MinimizeToTray()
{
    ShowWindow(g_hMainWnd, SW_HIDE);
    g_isMinimizedToTray = true;
    
    g_nid.uFlags = NIF_INFO;
    g_nid.dwInfoFlags = NIIF_INFO;
    wcscpy_s(g_nid.szInfoTitle, L"FRP Client");
    wcscpy_s(g_nid.szInfo, L"程序已最小化到系统托盘");
    Shell_NotifyIcon(NIM_MODIFY, &g_nid);
    g_nid.uFlags = NIF_ICON | NIF_TIP | NIF_MESSAGE;
}

// 从托盘恢复
void RestoreFromTray()
{
    ShowWindow(g_hMainWnd, SW_SHOW);
    SetForegroundWindow(g_hMainWnd);
    g_isMinimizedToTray = false;
}

// 设置自动启动
bool SetAutoStart(bool enable)
{
    HKEY hKey;
    const wchar_t* subKey = L"Software\\Microsoft\\Windows\\CurrentVersion\\Run";
    const wchar_t* valueName = L"FRPClientWhite";
    
    if (enable) {
        wchar_t exePath[MAX_PATH];
        GetModuleFileName(NULL, exePath, MAX_PATH);
        
        if (RegOpenKeyEx(HKEY_CURRENT_USER, subKey, 0, KEY_SET_VALUE, &hKey) == ERROR_SUCCESS) {
            RegSetValueEx(hKey, valueName, 0, REG_SZ, (BYTE*)exePath, 
                (wcslen(exePath) + 1) * sizeof(wchar_t));
            RegCloseKey(hKey);
            return true;
        }
    } else {
        if (RegOpenKeyEx(HKEY_CURRENT_USER, subKey, 0, KEY_SET_VALUE, &hKey) == ERROR_SUCCESS) {
            RegDeleteValue(hKey, valueName);
            RegCloseKey(hKey);
            return true;
        }
    }
    return false;
}

// 检查是否已设置自动启动
bool IsAutoStartEnabled()
{
    HKEY hKey;
    const wchar_t* subKey = L"Software\\Microsoft\\Windows\\CurrentVersion\\Run";
    const wchar_t* valueName = L"FRPClientWhite";
    
    if (RegOpenKeyEx(HKEY_CURRENT_USER, subKey, 0, KEY_QUERY_VALUE, &hKey) == ERROR_SUCCESS) {
        DWORD type, size;
        if (RegQueryValueEx(hKey, valueName, NULL, &type, NULL, &size) == ERROR_SUCCESS) {
            RegCloseKey(hKey);
            return true;
        }
        RegCloseKey(hKey);
    }
    return false;
}

// 加载应用配置
void LoadAppConfig()
{
    wchar_t currentDir[MAX_PATH];
    GetCurrentDirectory(MAX_PATH, currentDir);
    std::wstring configPath = std::wstring(currentDir) + L"\\client_config.ini";
    
    g_appConfig.autoStart = IsAutoStartEnabled();
    g_appConfig.minToTray = true;
    
    wchar_t buffer[MAX_PATH];
    
    GetPrivateProfileString(L"Settings", L"MinToTray", L"1", buffer, MAX_PATH, configPath.c_str());
    g_appConfig.minToTray = (wcstol(buffer, NULL, 10) != 0);
    
    GetPrivateProfileString(L"Settings", L"LastConfig", L"", buffer, MAX_PATH, configPath.c_str());
    g_appConfig.lastConfig = buffer;
}

// 保存应用配置
void SaveAppConfig()
{
    wchar_t currentDir[MAX_PATH];
    GetCurrentDirectory(MAX_PATH, currentDir);
    std::wstring configPath = std::wstring(currentDir) + L"\\client_config.ini";
    
    WritePrivateProfileString(L"Settings", L"MinToTray", 
        g_appConfig.minToTray ? L"1" : L"0", configPath.c_str());
    WritePrivateProfileString(L"Settings", L"LastConfig", 
        g_appConfig.lastConfig.c_str(), configPath.c_str());
}
