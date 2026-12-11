#include <QTimer>
#include <gazebo/common/Plugin.hh>
#include <gazebo/gui/GuiIface.hh>
#include <gazebo/gui/GuiPlugin.hh>
#include <gazebo/rendering/Scene.hh>
#include <gazebo/rendering/UserCamera.hh>

namespace gazebo
{
class SetRenderRatePlugin : public GUIPlugin
{
  Q_OBJECT

public:
  SetRenderRatePlugin() : GUIPlugin(), targetRate_(400.0)
  {
    this->setFixedSize(0, 0);
    this->move(-1000, -1000);
    this->hide();
  }

  void Load(sdf::ElementPtr _sdf) override
  {
    this->setFixedSize(0, 0);
    this->move(-1000, -1000);
    this->hide();

    if (_sdf && _sdf->HasElement("render_rate"))
    {
      this->targetRate_ = _sdf->Get<double>("render_rate");
    }

    auto *timer = new QTimer(this);
    QObject::connect(timer, &QTimer::timeout, this, [this, timer]() {
      this->hide();
      auto cam = gui::get_active_camera();
      if (cam)
      {
        cam->SetRenderRate(this->targetRate_);
        auto scene = cam->GetScene();
        if (scene)
        {
          // Workaround for Gazebo 11 dark-scene bug: toggle shadows on then off
          scene->SetShadowsEnabled(true);
          scene->SetShadowsEnabled(false);
        }
        gzmsg << "[SetRenderRatePlugin] Set user_camera render rate to "
              << this->targetRate_ << " Hz and refreshed shadows=off\n";
        timer->stop();
      }
    });
    timer->start(300);
  }

private:
  double targetRate_;
};

GZ_REGISTER_GUI_PLUGIN(SetRenderRatePlugin)
}  // namespace gazebo

#include "SetRenderRatePlugin.moc"
