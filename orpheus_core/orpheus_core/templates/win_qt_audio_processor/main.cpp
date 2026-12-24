#include "app_controller.h"
#include <QFile>
#include <QApplication>
#include <QComboBox>
#include <QDir>
#include <QFileDialog>
#include <QFileInfo>
#include <QFormLayout>
#include <QLabel>
#include <QProgressBar>
#include <QPushButton>
#include <QHBoxLayout>
#include <QVBoxLayout>
#include <QWidget>
#include <QTimer>
#include <QSettings>
#include <QSignalBlocker>

using namespace app;
static QString q(const std::string& s){return QString::fromUtf8(s.data(),qsizetype(s.size()));}
static bool load_default(AppController& controller){
#ifdef ORPHEUS_EMBED_PROFILES
    QFile f(":/orpheus/profiles.ophtune");
    if(!f.open(QIODevice::ReadOnly)||f.size()>64*1024*1024+20)
        return controller.load_bytes(nullptr,0,"Embedded profiles");
    auto bytes=f.readAll();
    return controller.load_bytes(reinterpret_cast<const uint8_t*>(bytes.constData()),size_t(bytes.size()),"Embedded profiles");
#else
    const auto path=QDir(QCoreApplication::applicationDirPath()).filePath("profiles.ophtune");
    return QFileInfo::exists(path)&&controller.load_file(std::filesystem::path(path.toStdWString()));
#endif
}
class Window final : public QWidget {
    AppController controller;
    std::vector<Device> ins,outs;
    QComboBox *source=new QComboBox,*input=new QComboBox,*output=new QComboBox,*profile=new QComboBox;
    QLabel *status=new QLabel("Stopped"),*details=new QLabel, *fileLabel=new QLabel;
    QProgressBar *water=new QProgressBar;
    QTimer timer;
    QSettings settings{QSettings::IniFormat,QSettings::UserScope,"Orpheus",QString::fromUtf8(product())};
    void showStatus(){status->setText(q(controller.status()));}
    void setDevices(QComboBox* box,std::vector<Device>& current,bool isInput){
        const QString old=box->currentData().toString();std::string error;
        if(!controller.enumerate(isInput,source->currentIndex()==1,current,error)){showStatus();return;}
        QSignalBlocker block(box);box->clear();box->addItem("Select device...");
        for(auto& d:current)box->addItem(q(d.name),QString::fromStdWString(d.id));
        int index=box->findData(old);box->setCurrentIndex(index>=0?index:0);
    }
    QWidget* selector(QComboBox* combo,bool isInput){
        auto w=new QWidget;auto row=new QHBoxLayout(w);row->setContentsMargins(0,0,0,0);
        combo->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);combo->setMinimumContentsLength(20);
        auto refresh=new QPushButton("Refresh");row->addWidget(combo,1);row->addWidget(refresh);
        connect(refresh,&QPushButton::clicked,this,[=]{setDevices(combo,isInput?ins:outs,isInput);});
        return w;
    }
    void profiles(){
        profile->clear();for(const auto& choice:controller.profiles())profile->addItem(q(choice.name),q(choice.id));
        fileLabel->setText(q(controller.file_label()));
    }
    void reload(const QString& path){
        if(controller.load_file(std::filesystem::path(path.toStdWString())))profiles();
        showStatus();
    }
    void apply(){
        const auto i=input->currentIndex(),o=output->currentIndex();
        if(i<1||o<1||size_t(i-1)>=ins.size()||size_t(o-1)>=outs.size()){
            controller.apply(Device{},Device{},false,0);showStatus();return;
        }
        if(controller.apply(ins[size_t(i-1)],outs[size_t(o-1)],source->currentIndex()==1,size_t(profile->currentIndex()))){
            settings.setValue("source",source->currentIndex());settings.setValue("input",input->currentData());settings.setValue("output",output->currentData());
            settings.sync();
        }
        showStatus();
    }
public:
    Window(){
        setWindowTitle(QString::fromUtf8(product()));resize(560,360);
        auto layout=new QVBoxLayout(this);auto form=new QFormLayout;
        source->addItems({"Microphone / capture","System playback / loopback"});
        form->addRow("Input type",source);form->addRow("Input",selector(input,true));
        profiles();form->addRow("Tuning",profile);
        auto group=new QWidget;auto row=new QHBoxLayout(group);row->setContentsMargins(0,0,0,0);
        auto load=new QPushButton("Load tuning file");row->addWidget(fileLabel,1);row->addWidget(load);
        form->addRow("Tuning file",group);form->addRow("Output",selector(output,false));layout->addLayout(form);
        auto buttons=new QHBoxLayout; auto run=new QPushButton("Apply"); auto stop=new QPushButton("Stop");buttons->addStretch();buttons->addWidget(run);buttons->addWidget(stop);layout->addLayout(buttons);
        status->setWordWrap(true);layout->addWidget(status);water->setRange(0,4800);water->setFormat("Buffer %v / %m frames");layout->addWidget(water);layout->addWidget(details);
        layout->addStretch();
        connect(source,&QComboBox::currentIndexChanged,this,[this]{setDevices(input,ins,true);});
        connect(run,&QPushButton::clicked,this,[this]{apply();});
        connect(stop,&QPushButton::clicked,this,[this]{controller.stop();showStatus();});
        connect(load,&QPushButton::clicked,this,[this]{auto p=QFileDialog::getOpenFileName(this,"Load tuning package",{},"Orpheus tuning (*.ophtune)");if(!p.isEmpty())reload(p);});
        source->setCurrentIndex(settings.value("source",1).toInt()==0?0:1);
        setDevices(input,ins,true);setDevices(output,outs,false);
        int i=input->findData(settings.value("input"));if(i>=0)input->setCurrentIndex(i);
        i=output->findData(settings.value("output"));if(i>=0)output->setCurrentIndex(i);
        if(load_default(controller))profiles();showStatus();
        connect(&timer,&QTimer::timeout,this,[this]{
            auto s=controller.poll();water->setMaximum(int(s.capacity));water->setValue(int(s.level));
            details->setText(QString("48 kHz / stereo / 128 frames | Under: %1 | Over: %2").arg(s.underruns).arg(s.overruns));
            showStatus();
        });timer.start(250);
    }
    ~Window() override {timer.stop();controller.stop();}
};
int main(int argc,char** argv){
    QApplication a(argc,argv);
    auto args=a.arguments();
    if(args.size()==3&&args[1]=="--verify-tuning"){
        AppController controller;
        if(!load_default(controller))return 2;
        return controller.verify(std::filesystem::path(args[2].toStdWString()));
    }
    Window w;w.show();
    if(args.size()==2&&args[1]=="--smoke-test")QTimer::singleShot(300,&a,&QApplication::quit);
    return a.exec();
}
