// Parking brake for a mobile robot in Gazebo Classic: while it is on, the robot's base is held where it was.
// The arm's joints push on the base with real torques, and the wheels then slide on the floor: a pick moved the
// Husky 10 cm and turned it by 6 degrees, enough to miss the box. A robot standing still with a box slides too,
// wheels not turning (the Husky with the UR10e 10 m, the Jackal 3 m). While braked, the base link is put back at
// its braked pose, with zero speed, after every physics step (the idea of Peter9991's park_base plugin, which
// does this whenever no drive command comes; here it is switched explicitly, so Nav2 driving is never affected).
// Two ways to brake
//   hard    nothing moves the robot (during a pick or place, warehouse_gripper pick.py)
//   park    the robot is held while no drive command comes, and drives as soon as one does, so another robot's
//           traffic guard can still ask it to back away (warehouse_navigation traffic_guard.py); it is held
//           again where it stopped, DRIVE_HOLD_S after the last command that moved it
// Interface
//   parking_brake   (std_srvs/SetBool)   true = hard brake, false = no brake (neither hard nor park)
//   park            (std_srvs/SetBool)   true = park brake (also in place of a hard brake), false = no brake
// SDF
//   <base_link>     the base link (default base_link; Gazebo may have merged it, then its parent is used)
//   <hold_idle>     true = never without a brake: "no brake" means the park brake, from the start (default false).
//                   The MiR needs it: the shaking of its arm slides it while it stands, even with locked wheels
//                   (2026-12-15: 22 cm in 30 s with the UR10e, 3 cm without an arm). A real MiR brakes at standstill.
//   <drive_topic>   the wheel controller's velocity command (geometry_msgs/Twist), relative to the namespace
#include <gazebo/common/Plugin.hh>
#include <gazebo/physics/physics.hh>
#include <gazebo_ros/node.hpp>
#include <geometry_msgs/msg/twist.hpp>
#include <rclcpp/rclcpp.hpp>
#include <std_srvs/srv/set_bool.hpp>

#include <atomic>
#include <cmath>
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
    released_ = sdf->Get<bool>("hold_idle", false).first ? PARK : OFF;
    mode_ = released_;
    hard_srv_ = node_->create_service<std_srvs::srv::SetBool>(
      "parking_brake",
      [this](std_srvs::srv::SetBool::Request::SharedPtr req, std_srvs::srv::SetBool::Response::SharedPtr res) {
        mode_ = req->data ? HARD : released_;
        res->success = true;
        res->message = req->data ? "brake on" : "brake off";
      });
    park_srv_ = node_->create_service<std_srvs::srv::SetBool>(
      "park",
      [this](std_srvs::srv::SetBool::Request::SharedPtr req, std_srvs::srv::SetBool::Response::SharedPtr res) {
        mode_ = req->data ? PARK : released_;
        res->success = true;
        res->message = req->data ? "parked" : "brake off";
      });
    const auto topic = sdf->Get<std::string>("drive_topic", "cmd_vel").first;
    drive_sub_ = node_->create_subscription<geometry_msgs::msg::Twist>(
      topic, 10, [this](geometry_msgs::msg::Twist::ConstSharedPtr m) {
        if (std::abs(m->linear.x) > 1e-3 || std::abs(m->linear.y) > 1e-3 || std::abs(m->angular.z) > 1e-3) {
          ++drive_count_;
        }
      });
    // after the physics step (and ros2_control), so the base ends every step where it was braked
    update_ = gazebo::event::Events::ConnectWorldUpdateEnd(std::bind(&ParkingBrake::OnUpdate, this));
  }

private:
  enum Mode { OFF, PARK, HARD };
  static constexpr double DRIVE_HOLD_S = 0.5;   // s (sim) after the last moving command before a parked robot is held

  void OnUpdate()
  {
    const double now = model_->GetWorld()->SimTime().Double();
    const unsigned count = drive_count_;
    if (count != seen_count_) {     // a command that moves the robot came since the last step
      seen_count_ = count;
      last_drive_ = now;
    }
    const Mode mode = mode_;
    if (mode == OFF || (mode == PARK && now - last_drive_ < DRIVE_HOLD_S)) {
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
  rclcpp::Service<std_srvs::srv::SetBool>::SharedPtr hard_srv_;
  rclcpp::Service<std_srvs::srv::SetBool>::SharedPtr park_srv_;
  rclcpp::Subscription<geometry_msgs::msg::Twist>::SharedPtr drive_sub_;
  gazebo::event::ConnectionPtr update_;
  Mode released_{OFF};            // the mode "no brake" stands for (hold_idle)
  std::atomic<Mode> mode_{OFF};
  std::atomic<unsigned> drive_count_{0};
  unsigned seen_count_{0};
  double last_drive_{-1e9};
  bool held_{false};
  ignition::math::Pose3d pose_;
};

GZ_REGISTER_MODEL_PLUGIN(ParkingBrake)

}  // namespace warehouse_gripper
