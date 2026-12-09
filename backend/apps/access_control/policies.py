from apps.accounts import two_step

PERMISSIONS = [
    ("access_control.member.view", "View staff members"),
    ("access_control.member.create", "Add staff members"),
    ("access_control.member.edit", "Change staff status and role assignments"),
    ("access_control.role.view", "View roles"),
    ("access_control.role.create", "Make custom roles, by copying a role"),
    ("access_control.role.edit", "Change and delete custom roles"),
    ("access_control.permission.view", "See the list of permissions"),
    (
        "access_control.member.unpause",
        "Let someone sign in again after too many wrong passwords",
    ),
]

if two_step.ENABLED:  # step 5.5, paused: no permissions while it is off
    PERMISSIONS += [
        (
            "access_control.member.two_step_reset",
            "Turn off someone's two-step sign-in when they lose their phone",
        ),
        ("access_control.two_step.require", "Choose who must use two-step sign-in"),
    ]
