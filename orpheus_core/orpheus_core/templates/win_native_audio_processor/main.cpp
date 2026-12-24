#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <commctrl.h>
#include <commdlg.h>
#include <shellapi.h>
#include <algorithm>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <limits>
#include <memory>
#include <string>
#include <vector>
#include "app_controller.h"

#ifdef _MSC_VER
#pragma comment(linker,"/manifestdependency:\"type='win32' name='Microsoft.Windows.Common-Controls' version='6.0.0.0' processorArchitecture='*' publicKeyToken='6595b64144ccf1df' language='*'\"")
#endif

namespace {
constexpr int source_id=1001, input_id=1002, refresh_in_id=1003,
              profile_id=1004, load_id=1005, output_id=1006,
              refresh_out_id=1007, apply_id=1008, stop_id=1009;
constexpr UINT timer_id=1, embedded_resource_id=101;
constexpr int min_width=550, min_height=430;

std::wstring wide(const std::string& s) {
    if(s.empty()) return {};
    if(s.size()>size_t(std::numeric_limits<int>::max())) return L"(Text too long)";
    int n=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,s.data(),int(s.size()),nullptr,0);
    if(n<=0) return L"(Invalid UTF-8)";
    std::wstring result(size_t(n),L'\0');
    if(MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,s.data(),int(s.size()),result.data(),n)!=n)
        return L"(Invalid UTF-8)";
    return result;
}
std::string utf8(const std::wstring& s) {
    if(s.empty()) return {};
    if(s.size()>size_t(std::numeric_limits<int>::max())) return "(Text too long)";
    int n=WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,s.data(),int(s.size()),nullptr,0,nullptr,nullptr);
    if(n<=0) return "(Invalid UTF-16)";
    std::string result(size_t(n),'\0');
    if(WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,s.data(),int(s.size()),result.data(),n,nullptr,nullptr)!=n)
        return "(Invalid UTF-16)";
    return result;
}
std::filesystem::path executable_dir() {
    std::vector<wchar_t> buf(512);
    while(buf.size()<=32768) {
        DWORD n=GetModuleFileNameW(nullptr,buf.data(),DWORD(buf.size()));
        if(n==0) return {};
        if(n<buf.size()) return std::filesystem::path(std::wstring(buf.data(),n)).parent_path();
        buf.resize(buf.size()*2);
    }
    return {};
}
bool load_default(app::AppController& controller) {
#ifdef ORPHEUS_EMBED_PROFILES
    HRSRC resource=FindResourceW(nullptr,MAKEINTRESOURCEW(embedded_resource_id),RT_RCDATA);
    if(!resource) return false;
    HGLOBAL handle=LoadResource(nullptr,resource);
    if(!handle) return false;
    const void* data=LockResource(handle);
    DWORD size=SizeofResource(nullptr,resource);
    return data&&size&&controller.load_bytes(static_cast<const uint8_t*>(data),size,"Embedded profiles");
#else
    auto path=executable_dir();
    if(path.empty()) return false;
    path/=L"profiles.ophtune";
    std::error_code ec;
    return std::filesystem::is_regular_file(path,ec)&&!ec&&controller.load_file(path);
#endif
}
void enable_dpi_awareness() {
    using SetContext=BOOL(WINAPI*)(DPI_AWARENESS_CONTEXT);
    HMODULE user=GetModuleHandleW(L"user32.dll");
    auto set_context=reinterpret_cast<SetContext>(GetProcAddress(user,"SetProcessDpiAwarenessContext"));
    if(set_context&&set_context(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)) return;
    SetProcessDPIAware();
}
UINT window_dpi(HWND w) {
    using GetDpi=UINT(WINAPI*)(HWND);
    HMODULE user=GetModuleHandleW(L"user32.dll");
    auto get_dpi=reinterpret_cast<GetDpi>(GetProcAddress(user,"GetDpiForWindow"));
    if(get_dpi&&w) { const UINT d=get_dpi(w); if(d) return d; }
    HDC dc=GetDC(w);
    int d=dc?GetDeviceCaps(dc,LOGPIXELSX):96;
    if(dc) ReleaseDC(w,dc);
    return d>0?UINT(d):96;
}
RECT adjusted_rect(int w,int h,UINT dpi,DWORD style) {
    RECT r{0,0,MulDiv(w,int(dpi),96),MulDiv(h,int(dpi),96)};
    using Adjust=BOOL(WINAPI*)(LPRECT,DWORD,BOOL,DWORD,UINT);
    auto fn=reinterpret_cast<Adjust>(GetProcAddress(GetModuleHandleW(L"user32.dll"),"AdjustWindowRectExForDpi"));
    if(fn) fn(&r,style,FALSE,0,dpi);else AdjustWindowRectEx(&r,style,FALSE,0);
    return r;
}
std::wstring settings_key() {
    // product() is a trusted, export-validated UTF-8 label. Registry values
    // contain only optional endpoint preferences, no profile path or secret.
    return L"Software\\Orpheus\\Win32AudioProcessor\\"+wide(app::product());
}
std::wstring setting_text(const wchar_t* name) {
    DWORD size=0;
    auto key=settings_key();
    if(RegGetValueW(HKEY_CURRENT_USER,key.c_str(),name,RRF_RT_REG_SZ,nullptr,nullptr,&size)!=ERROR_SUCCESS||
       size<sizeof(wchar_t)||size>65536) return {};
    std::vector<wchar_t> text(size/sizeof(wchar_t)+1,L'\0');
    DWORD provided=size;
    if(RegGetValueW(HKEY_CURRENT_USER,key.c_str(),name,RRF_RT_REG_SZ,nullptr,text.data(),&provided)!=ERROR_SUCCESS)
        return {};
    return std::wstring(text.data());
}
bool setting_loopback() {
    DWORD val=1,size=sizeof(val);
    auto key=settings_key();
    if(RegGetValueW(HKEY_CURRENT_USER,key.c_str(),L"Loopback",RRF_RT_REG_DWORD,nullptr,&val,&size)!=ERROR_SUCCESS)
        return true;
    return val!=0;
}
void save_settings(bool loopback,const std::wstring& input,const std::wstring& output) {
    HKEY key{};
    auto path=settings_key();
    if(RegCreateKeyExW(HKEY_CURRENT_USER,path.c_str(),0,nullptr,REG_OPTION_NON_VOLATILE,KEY_SET_VALUE,nullptr,&key,nullptr)!=ERROR_SUCCESS)
        return;
    DWORD flag=loopback?1:0;
    RegSetValueExW(key,L"Loopback",0,REG_DWORD,reinterpret_cast<const BYTE*>(&flag),sizeof(flag));
    const auto put=[&](const wchar_t* name,const std::wstring& value) {
        if(value.size()<=32767)
            RegSetValueExW(key,name,0,REG_SZ,reinterpret_cast<const BYTE*>(value.c_str()),DWORD((value.size()+1)*sizeof(wchar_t)));
    };
    put(L"Input",input);put(L"Output",output);RegCloseKey(key);
}

class Window {
    HINSTANCE instance_;
    HWND hwnd_{}, title_{}, subtitle_{}, source_{}, input_{}, refresh_in_{}, profile_{},
         load_{}, file_{}, output_{}, refresh_out_{}, apply_{}, stop_{}, status_{}, water_{}, details_{}, tooltip_{};
    HWND input_type_label_{}, input_label_{}, profile_label_{}, file_label_{}, output_label_{};
    HFONT font_{}, heading_font_{};
    UINT dpi_=96;
    bool smoke_=false, refreshing_=false;
    app::AppController controller_;
    std::vector<app::Device> ins_, outs_;
    std::wstring tooltip_text_;
    std::wstring local_notice_;
    std::string notice_at_status_;
    std::vector<HWND> controls_;

    int px(int x) const {return MulDiv(x,int(dpi_),96);}
    HWND control(const wchar_t* cls,const wchar_t* text,DWORD style,int id=0,DWORD ex=0) {
        HWND c=CreateWindowExW(ex,cls,text,WS_CHILD|WS_VISIBLE|style,0,0,0,0,hwnd_,
                               reinterpret_cast<HMENU>(INT_PTR(id)),instance_,nullptr);
        if(c) controls_.push_back(c);
        return c;
    }
    HWND label(const wchar_t* text) { return control(L"STATIC",text,SS_LEFT); }
    HWND combo(int id) {return control(L"COMBOBOX",L"",CBS_DROPDOWNLIST|CBS_NOINTEGRALHEIGHT|WS_TABSTOP|WS_VSCROLL,id);}
    HWND button(const wchar_t* text,int id) {return control(L"BUTTON",text,BS_PUSHBUTTON|WS_TABSTOP,id);}
    void set_fonts() {
        HFONT old=font_,old_heading=heading_font_;
        font_=CreateFontW(-px(14),0,0,0,FW_NORMAL,FALSE,FALSE,FALSE,DEFAULT_CHARSET,OUT_DEFAULT_PRECIS,
                         CLIP_DEFAULT_PRECIS,CLEARTYPE_QUALITY,DEFAULT_PITCH|FF_DONTCARE,L"Segoe UI");
        heading_font_=CreateFontW(-px(20),0,0,0,FW_SEMIBOLD,FALSE,FALSE,FALSE,DEFAULT_CHARSET,OUT_DEFAULT_PRECIS,
                                 CLIP_DEFAULT_PRECIS,CLEARTYPE_QUALITY,DEFAULT_PITCH|FF_DONTCARE,L"Segoe UI");
        for(auto c:controls_) SendMessageW(c,WM_SETFONT,WPARAM(c==title_&&heading_font_?heading_font_:(font_?font_:GetStockObject(DEFAULT_GUI_FONT))),TRUE);
        if(old) DeleteObject(old);
        if(old_heading) DeleteObject(old_heading);
    }
    void set_text(HWND c,const std::wstring& text) {SetWindowTextW(c,text.c_str());}
    void show_status() {
        if(!local_notice_.empty()&&notice_at_status_==controller_.status()) set_text(status_,local_notice_);
        else {local_notice_.clear();set_text(status_,wide(controller_.status()));}
        EnableWindow(apply_,!controller_.switching());
        EnableWindow(stop_,controller_.running()||controller_.switching());
        EnableWindow(load_,!controller_.switching());
    }
    void notice(const std::wstring& message) {
        local_notice_=message;notice_at_status_=controller_.status();show_status();
    }
    bool loopback() const {return SendMessageW(source_,CB_GETCURSEL,0,0)==1;}
    static int choose_index(HWND c) {
        LRESULT i=SendMessageW(c,CB_GETCURSEL,0,0);
        if(i==CB_ERR) return -1;
        LRESULT data=SendMessageW(c,CB_GETITEMDATA,WPARAM(i),0);
        return data==CB_ERR?-1:int(data);
    }
    static bool insert(HWND c,const std::wstring& label,LPARAM data) {
        LRESULT row=SendMessageW(c,CB_ADDSTRING,0,reinterpret_cast<LPARAM>(label.c_str()));
        if(row==CB_ERR||row==CB_ERRSPACE) return false;
        return SendMessageW(c,CB_SETITEMDATA,WPARAM(row),data)!=CB_ERR;
    }
    const app::Device* selected(HWND c,const std::vector<app::Device>& devices) const {
        const int i=choose_index(c);
        return i>=0&&size_t(i)<devices.size()?&devices[size_t(i)]:nullptr;
    }
    std::wstring selected_id(HWND c,const std::vector<app::Device>& devices) const {
        const auto* d=selected(c,devices);
        return d?d->id:std::wstring{};
    }
    bool populate_devices(HWND c,const std::vector<app::Device>& devices,const std::wstring& keep) {
        SendMessageW(c,CB_RESETCONTENT,0,0);
        if(!insert(c,L"Select device...",-1)) return false;
        int chosen=0;
        for(size_t i=0;i<devices.size();++i) {
            if(i>size_t(std::numeric_limits<int>::max())) return false;
            if(!insert(c,wide(devices[i].name),LPARAM(i))) return false;
            if(!keep.empty()&&devices[i].id==keep) chosen=int(i+1);
        }
        SendMessageW(c,CB_SETCURSEL,WPARAM(chosen),0);
        return true;
    }
    bool populate_profiles() {
        SendMessageW(profile_,CB_RESETCONTENT,0,0);
        const auto& choices=controller_.profiles();
        for(size_t i=0;i<choices.size();++i)
            if(!insert(profile_,wide(choices[i].name),LPARAM(i))) return false;
        SendMessageW(profile_,CB_SETCURSEL,0,0);
        set_text(file_,controller_.file_label().empty()?L"No tuning package":wide(controller_.file_label()));
        return choices.size()>=2;
    }
    void refresh(bool is_input,const std::wstring& preferred={}) {
        HWND c=is_input?input_:output_;
        auto& devices=is_input?ins_:outs_;
        const auto keep=preferred.empty()?selected_id(c,devices):preferred;
        std::string error;
        refreshing_=true;
        if(!controller_.enumerate(is_input,loopback(),devices,error)) {
            refreshing_=false;notice(wide(error));return;
        }
        const bool ok=populate_devices(c,devices,keep);
        refreshing_=false;
        if(!ok) {notice(L"Could not populate device list.");EnableWindow(apply_,FALSE);return;}
    }
    void apply() {
        auto* in=selected(input_,ins_);auto* out=selected(output_,outs_);
        int p=choose_index(profile_);
        if(!in||!out||p<0) {notice(L"Select both endpoints and a tuning mode.");return;}
        if(loopback()&&in->id==out->id) {
            notice(L"Loopback input and playback output must be different devices.");return;
        }
        local_notice_.clear();
        const bool accepted=controller_.apply(*in,*out,loopback(),size_t(p));
        if(accepted&&!smoke_)save_settings(loopback(),in->id,out->id);
        show_status();
    }
    void stop() {
        controller_.stop();local_notice_.clear();show_status();
    }
    void open_file() {
        if(controller_.switching()) return;
        std::vector<wchar_t> buffer(32768,L'\0');
        const wchar_t filter[]=L"Orpheus tuning package (*.ophtune)\0*.ophtune\0All files (*.*)\0*.*\0\0";
        OPENFILENAMEW dlg{};
        dlg.lStructSize=sizeof(dlg);dlg.hwndOwner=hwnd_;dlg.lpstrFilter=filter;
        dlg.lpstrFile=buffer.data();dlg.nMaxFile=DWORD(buffer.size());dlg.lpstrDefExt=L"ophtune";
        dlg.Flags=OFN_FILEMUSTEXIST|OFN_PATHMUSTEXIST|OFN_EXPLORER|OFN_NOCHANGEDIR;
        if(GetOpenFileNameW(&dlg)) {
            local_notice_.clear();
            if(controller_.load_file(std::filesystem::path(buffer.data()))) {
                if(!populate_profiles()) {notice(L"Could not populate tuning profiles.");return;}
            }
            show_status();
        } else if(CommDlgExtendedError()!=0) notice(L"Cannot open tuning file selector.");
    }
    void tick() {
        const auto s=controller_.poll();
        SendMessageW(water_,PBM_SETRANGE32,0,s.capacity?s.capacity:4800);
        SendMessageW(water_,PBM_SETPOS,s.level,0);
        std::wstring stats=L"48 kHz  /  stereo  /  128 frames     Buffer: "+std::to_wstring(s.level)+L" / "+std::to_wstring(s.capacity)+
            L"     Under: "+std::to_wstring(s.underruns)+L"     Over: "+std::to_wstring(s.overruns);
        set_text(details_,stats);show_status();
    }
    void add_tip(HWND target) {
        TOOLINFOW t{};t.cbSize=sizeof(t);t.uFlags=TTF_IDISHWND|TTF_SUBCLASS;t.hwnd=hwnd_;
        t.uId=UINT_PTR(target);t.lpszText=LPSTR_TEXTCALLBACKW;
        SendMessageW(tooltip_,TTM_ADDTOOLW,0,reinterpret_cast<LPARAM>(&t));
    }
    bool create_controls() {
        title_=label(L"Audio Processor");
        subtitle_=label(L"Select input, tuning and output. Apply starts playback.");
        input_type_label_=label(L"Input type"); source_=combo(source_id);
        input_label_=label(L"Input device");input_=combo(input_id);refresh_in_=button(L"Refresh",refresh_in_id);
        profile_label_=label(L"Tuning"); profile_=combo(profile_id);
        file_label_=label(L"Tuning file");file_=control(L"STATIC",L"",SS_PATHELLIPSIS);load_=button(L"Load file...",load_id);
        output_label_=label(L"Output device");output_=combo(output_id);refresh_out_=button(L"Refresh",refresh_out_id);
        apply_=control(L"BUTTON",L"Apply",BS_DEFPUSHBUTTON|WS_TABSTOP,apply_id);
        stop_=button(L"Stop",stop_id);
        status_=label(L"Stopped");water_=control(PROGRESS_CLASSW,L"",PBS_SMOOTH);
        details_=label(L"");
        if(controls_.size()!=20) return false;
        // Tooltip makes selected labels accessible even when a long device name
        // must be clipped to the visible width of the native combo.
        tooltip_=CreateWindowExW(WS_EX_TOPMOST,TOOLTIPS_CLASSW,nullptr,WS_POPUP|TTS_ALWAYSTIP,
                                 CW_USEDEFAULT,CW_USEDEFAULT,CW_USEDEFAULT,CW_USEDEFAULT,hwnd_,nullptr,instance_,nullptr);
        if(tooltip_) {
            SendMessageW(tooltip_,TTM_SETMAXTIPWIDTH,0,px(440));
            add_tip(input_);add_tip(output_);add_tip(profile_);add_tip(file_);
        }
        if(!insert(source_,L"Microphone / capture",0)||!insert(source_,L"System playback / loopback",1)) return false;
        SendMessageW(source_,CB_SETCURSEL,smoke_?1:WPARAM(setting_loopback()?1:0),0);
        if(!populate_devices(input_,ins_,{})||!populate_devices(output_,outs_,{}))return false;
        if(!populate_profiles())return false;
        dpi_=window_dpi(hwnd_);set_fonts();
        // Default package can be loaded and preflighted without opening devices.
        const bool loaded=load_default(controller_);
        if(loaded&&!populate_profiles()) return false;
#ifdef ORPHEUS_EMBED_PROFILES
        if(!loaded) notice(L"Embedded tuning package unavailable; direct/default still selectable.");
#endif
        if(!smoke_) {
            refresh(true,setting_text(L"Input"));
            refresh(false,setting_text(L"Output"));
        }
        tick();
        return SetTimer(hwnd_,timer_id,250,nullptr)!=0;
    }
    void layout() {
        RECT r{};GetClientRect(hwnd_,&r);
        const int w=r.right-r.left,h=r.bottom-r.top;
        const int m=px(20), labelw=px(116), gap=px(10), x=m+labelw+gap, rowh=px(36), b=px(98);
        const int right=w-m;
        auto place=[&](HWND c,int left,int top,int width,int height) {
            MoveWindow(c,left,top,std::max(1,width),std::max(1,height),TRUE);
        };
        place(title_,m,px(12),right-m,px(28));
        place(subtitle_,m,px(42),right-m,px(24));
        const int labeloffset=px(4), row0=px(76);
        auto row=[&](int i,HWND l,HWND c,HWND btt=nullptr,bool is_combo=true) {
            int y=row0+i*rowh;
            place(l,m,y+labeloffset,labelw,px(26));
            const int width=btt?right-b-gap-x:right-x;
            // A combobox's requested height includes dropdown list height;
            // its visible closed rectangle is constrained to an item row.
            place(c,x,y,width,is_combo?px(224):px(26));
            if(is_combo)SendMessageW(c,CB_SETDROPPEDWIDTH,WPARAM(std::max(1,width)),0);
            if(btt)place(btt,right-b,y,b,px(28));
        };
        row(0,input_type_label_,source_);
        row(1,input_label_,input_,refresh_in_);
        row(2,profile_label_,profile_);
        row(3,file_label_,file_,load_,false);
        row(4,output_label_,output_,refresh_out_);
        const int button_y=row0+5*rowh+px(10);
        place(apply_,right-2*b-gap,button_y,b,px(32));
        place(stop_,right-b,button_y,b,px(32));
        const int status_y=button_y+px(46);
        const int water_y=h-px(58), details_y=h-px(34);
        place(status_,m,status_y,right-m,std::max(px(32),water_y-status_y-px(8)));
        place(water_,m,water_y,right-m,px(15));
        place(details_,m,details_y,right-m,px(27));
    }
    LRESULT handle(UINT msg,WPARAM wp,LPARAM lp) {
        switch(msg) {
        case WM_CREATE:
            if(!create_controls())return -1;
            layout();return 0;
        case WM_SIZE:
            if(wp!=SIZE_MINIMIZED&&details_)layout();return 0;
        case WM_GETMINMAXINFO: {
            auto* mm=reinterpret_cast<MINMAXINFO*>(lp);
            const RECT r=adjusted_rect(min_width,min_height,dpi_,DWORD(GetWindowLongPtrW(hwnd_,GWL_STYLE)));
            mm->ptMinTrackSize={r.right-r.left,r.bottom-r.top};return 0;
        }
        case WM_DPICHANGED: {
            dpi_=HIWORD(wp);if(!dpi_)dpi_=96;set_fonts();
            auto* r=reinterpret_cast<const RECT*>(lp);
            SetWindowPos(hwnd_,nullptr,r->left,r->top,r->right-r->left,r->bottom-r->top,SWP_NOZORDER|SWP_NOACTIVATE);
            layout();return 0;
        }
        case WM_COMMAND:
            if(refreshing_)return 0;
            switch(LOWORD(wp)) {
            case source_id: if(HIWORD(wp)==CBN_SELCHANGE) { ins_.clear(); populate_devices(input_,ins_,{}); refresh(true); }break;
            case refresh_in_id: if(HIWORD(wp)==BN_CLICKED)refresh(true);break;
            case refresh_out_id: if(HIWORD(wp)==BN_CLICKED)refresh(false);break;
            case load_id: if(HIWORD(wp)==BN_CLICKED)open_file();break;
            case apply_id: if(HIWORD(wp)==BN_CLICKED)apply();break;
            case stop_id: if(HIWORD(wp)==BN_CLICKED)stop();break;
            }return 0;
        case WM_NOTIFY: {
            auto* hdr=reinterpret_cast<NMHDR*>(lp);
            if(hdr&&hdr->hwndFrom==tooltip_&&hdr->code==TTN_GETDISPINFOW) {
                auto* hint=reinterpret_cast<NMTTDISPINFOW*>(lp);
                HWND target=reinterpret_cast<HWND>(hdr->idFrom);
                const app::Device* device=target==input_?selected(input_,ins_):target==output_?selected(output_,outs_):nullptr;
                if(device) tooltip_text_=wide(device->name);
                else if(target==profile_) {
                    int p=choose_index(profile_);
                    tooltip_text_=p>=0&&size_t(p)<controller_.profiles().size()?wide(controller_.profiles()[size_t(p)].name):L"";
                }else if(target==file_)tooltip_text_=wide(controller_.file_label());else tooltip_text_.clear();
                hint->lpszText=tooltip_text_.data();return 0;
            }break;
        }
        case WM_TIMER: if(wp==timer_id){tick();return 0;}break;
        case WM_CLOSE: DestroyWindow(hwnd_);return 0;
        case WM_DESTROY: KillTimer(hwnd_,timer_id);controller_.stop();PostQuitMessage(0);return 0;
        }
        return DefWindowProcW(hwnd_,msg,wp,lp);
    }
public:
    explicit Window(HINSTANCE instance,bool smoke):instance_(instance),smoke_(smoke){}
    ~Window() {
        if(hwnd_&&IsWindow(hwnd_))DestroyWindow(hwnd_);
        if(font_)DeleteObject(font_);
        if(heading_font_)DeleteObject(heading_font_);
    }
    static LRESULT CALLBACK procedure(HWND hwnd,UINT msg,WPARAM wp,LPARAM lp) {
        Window* self=reinterpret_cast<Window*>(GetWindowLongPtrW(hwnd,GWLP_USERDATA));
        if(msg==WM_NCCREATE) {
            self=static_cast<Window*>(reinterpret_cast<CREATESTRUCTW*>(lp)->lpCreateParams);
            self->hwnd_=hwnd;SetWindowLongPtrW(hwnd,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(self));
        }
        if(!self)return DefWindowProcW(hwnd,msg,wp,lp);
        return self->handle(msg,wp,lp);
    }
    bool create(int show_command) {
        WNDCLASSEXW cls{};cls.cbSize=sizeof(cls);cls.lpfnWndProc=procedure;
        cls.hInstance=instance_;cls.hCursor=LoadCursorW(nullptr,IDC_ARROW);
        cls.hIcon=LoadIconW(nullptr,IDI_APPLICATION);cls.hbrBackground=GetSysColorBrush(COLOR_WINDOW);
        cls.lpszClassName=L"OrpheusNativeAudioProcessor";cls.style=CS_HREDRAW|CS_VREDRAW;
        if(!RegisterClassExW(&cls)&&GetLastError()!=ERROR_CLASS_ALREADY_EXISTS)return false;
        constexpr DWORD style=WS_OVERLAPPEDWINDOW|WS_CLIPCHILDREN;
        RECT rect=adjusted_rect(620,446,window_dpi(nullptr),style);
        HWND h=CreateWindowExW(WS_EX_CONTROLPARENT,cls.lpszClassName,wide(app::product()).c_str(),style,
                               CW_USEDEFAULT,CW_USEDEFAULT,rect.right-rect.left,rect.bottom-rect.top,
                               nullptr,nullptr,instance_,this);
        if(!h)return false;
        if(!smoke_) {ShowWindow(h,show_command);UpdateWindow(h);}
        return true;
    }
    bool smoke_test(std::ostream& report) {
        // No enumeration, endpoint open, playback, or registry operations:
        // fixture verifies native controls with long and duplicate labels.
        app::Device a{},b{};a.id=L"first-stable-id";b.id=L"second-stable-id";
        a.name=b.name=std::string(240,'A');ins_={a,b};
        if(!populate_devices(input_,ins_,b.id)||selected_id(input_,ins_)!=b.id)return false;
        std::swap(ins_[0],ins_[1]);
        if(!populate_devices(input_,ins_,b.id)||selected_id(input_,ins_)!=b.id)return false;
        if(!populate_devices(input_,ins_,L"missing")||selected(input_,ins_))return false;
        if(choose_index(profile_)!=0||controller_.running()||controller_.switching())return false;
        for(const int width:{min_width,780}) {
            RECT rect=adjusted_rect(width,min_height,dpi_,DWORD(GetWindowLongPtrW(hwnd_,GWL_STYLE)));
            SetWindowPos(hwnd_,nullptr,0,0,rect.right-rect.left,rect.bottom-rect.top,SWP_NOMOVE|SWP_NOZORDER|SWP_NOACTIVATE);
            layout();RECT client{};GetClientRect(hwnd_,&client);
            for(HWND c:controls_) {
                RECT cr{};if(!GetWindowRect(c,&cr))return false;
                MapWindowPoints(nullptr,hwnd_,reinterpret_cast<POINT*>(&cr),2);
                if(cr.left<0||cr.top<0||cr.right>client.right||cr.bottom>client.bottom||cr.right<=cr.left||cr.bottom<=cr.top) {
                    report<<"Control outside client: "<<GetDlgCtrlID(c)<<"\n";return false;
                }
            }
        }
        report<<"WIN32 UI SMOKE PASS\n"
              <<"Native controls: "<<controls_.size()<<"\n"
              <<"Stable ID duplicate-label/reordered/disappeared selection: PASS\n"
              <<"Minimum and expanded width control bounds: PASS\n"
              <<"Direct default: PASS\n"
              <<"Profiles: "<<controller_.profiles().size()<<"\n"
              <<"Device enumeration/opening/playback: none\n";
        return true;
    }
    int event_loop() {
        MSG message{};
        int result;
        while((result=GetMessageW(&message,nullptr,0,0))>0) {
            if(!IsDialogMessageW(hwnd_,&message)){TranslateMessage(&message);DispatchMessageW(&message);}
        }
        return result<0?1:int(message.wParam);
    }
};
}

int WINAPI wWinMain(HINSTANCE instance,HINSTANCE,PWSTR,int show_command) {
    int argc=0;LPWSTR* raw=CommandLineToArgvW(GetCommandLineW(),&argc);
    if(!raw)return 1;
    struct ArgsDeleter {void operator()(void* p)const {LocalFree(p);}};
    std::unique_ptr<void,ArgsDeleter> args(raw);
    try {
        if(argc==3&&std::wstring(raw[1])==L"--verify-tuning") {
            app::AppController controller;
            if(!load_default(controller))return 2;
            return controller.verify(std::filesystem::path(raw[2]));
        }
        const bool smoke=(argc==2||argc==3)&&std::wstring(raw[1])==L"--smoke-test";
        if(argc!=1&&!smoke)return 1;
        enable_dpi_awareness();
        INITCOMMONCONTROLSEX icc{sizeof(icc),ICC_PROGRESS_CLASS|ICC_WIN95_CLASSES};
        if(!InitCommonControlsEx(&icc))return 1;
        Window window(instance,smoke);
        if(!window.create(show_command))return 1;
        if(smoke) {
            std::filesystem::path report=argc==3?std::filesystem::path(raw[2]):executable_dir()/L"win32-smoke-report.txt";
            std::ofstream log(report,std::ios::binary|std::ios::trunc);
            if(!log)return 3;
            bool ok=window.smoke_test(log);
            if(!ok)log<<"WIN32 UI SMOKE FAILED\n";
            log.flush();return !log?3:ok?0:1;
        }
        return window.event_loop();
    } catch(...) {
        return 1;
    }
}
