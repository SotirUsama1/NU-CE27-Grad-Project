// Parking brake for a mobile robot in Gazebo Classic: while it is on, the robot's base is held where it was.
// The arm's joints push on the base with real torques, and the wheels then slide on the floor: a pick moved the
// Husky 10 cm and turned it by 6 degrees, enough to miss the box. While braked, the base link is put back at
// its braked pose, with zero speed, after every physics step (the idea of Peter9991's park_base plugin, which
// does this whenever no drive command comes; here it is switched explicitly, so Nav2 driving is never affected).
// Interface
//   parking_brake   (std_srvs/SetBool)   true holds the base, false lets it go
// SDF
//   <base_link>   the base link (default base_link; Gazebo may have merged it, then its parent is used)
#include <gazebo/common/Plugin.hh>
#include <gazebo/physics/physics.hh>
#include <gazebo_ros/node.hpp>
#include <rclcpp/rclcpp.hpp>
#include <std_srvs/srv/set_bool.hpp>

#include <atomic>
#include <memory>
#include <string>

namespace warehouse_gripper
{

class ParkingBrake : public gazebo::ModelPlugin
{
public:
  void Load(gazebo::physics::ModelPtr model, sdf::ElementPtr sdf) override
  {
    model_ = model;
    node_ = gazebo_ros::Node::Get(sdf);
    const auto name = sdf->Get<std::string>("base_link", "base_link").first;
    base_ = model->GetLink(name);
    if (!base_) {
      base_ = model->GetLink("base_footprint");
    }
    if (!base_) {
      RCLCPP_ERROR(node_->get_logger(), "parking_brake: no link %s on %s", name.c_str(), model->GetName().c_str());
      return;
    }
    srv_ = node_->create_service<std_srvs::srv::SetBool>(
      "parking_brake",
      [this](std_srvs::srv::SetBool::Request::SharedPtr req, std_srvs::srv::SetBool::Response::SharedPtr res) {
        want_ = req->data;
        res->success = true;
        res->message = req->data ? "brake on" : "brake off";
      });
    // after the physics step (and ros2_control), so the base ends every step where it was braked
    update_ = gazebo::event::Events::ConnectWorldUpdateEnd(std::bind(&ParkingBrake::OnUpdate, this));
  }

private:
  void OnUpdate()
  {
    if (!want_) {
      held_ = false;
      return;
    }
    if (!held_) {
      pose_ = base_->WorldPose();
      held_ = true;
    }
    base_->SetWorldPose(pose_, true, true);
    base_->SetLinearVel(ignition::math::Vector3d::Zero);
    base_->SetAngularVel(ignition::math::Vector3d::Zero);
  }

  gazebo::physics::ModelPtr model_;
  gazebo::physics::LinkPtr base_;
  gazebo_ros::Node::SharedPtr node_;
  rclcpp::Service<std_srvs::srv::SetBool>::SharedPtr srv_;
  gazebo::event::ConnectionPtr update_;
  std::atomic<bool> want_{false};
  bool held_{false};
  ignition::math::Pose3d pose_;
};

GZ_REGISTER_MODEL_PLUGIN(ParkingBrake)

}  // namespace warehouse_gripper
