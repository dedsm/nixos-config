{
  pkgs,
  user,
  ...
}:
let
  # US International with AltGr dead keys. One file, so fetched here instead of
  # packaged; listed as manual-only in scripts/update-packages.sh.
  usAltgrIntl = pkgs.fetchurl {
    url = "https://raw.githubusercontent.com/carjorvaz/macos-us-altgr-intl/0f9badc52f97a93ddc5c1f5b33222c69a9a8da9d/us-altgr-intl.keylayout";
    hash = "sha256-fqi1l92dAod5RmQeaDJQ/fnp6umePL/zApPzyKGrUSM=";
  };
in
{
  imports = [
    # Add darwin specific modules here
    ./aerospace
  ];

  nix.optimise.automatic = true;

  # Automatic garbage collection of old generations. Home-manager is embedded in
  # the darwin system generation (useUserPackages), so pruning system
  # generations reclaims old home closures too. Active dev shells pinned by
  # direnv gcroots are always protected regardless of age. Note: launchd uses
  # `interval` (StartCalendarInterval), not systemd's `dates`.
  nix.gc = {
    automatic = true;
    interval = {
      Weekday = 0;
      Hour = 3;
      Minute = 0;
    };
    options = "--delete-older-than 30d";
  };

  nix.settings = {
    experimental-features = [
      "nix-command"
      "flakes"
    ];
    # Same as the NixOS defaults manwe runs on: one concurrent derivation per
    # CPU ("auto"), and each derivation's NIX_BUILD_CORES set to all CPUs (0).
    max-jobs = "auto";
    cores = 0;

    substituters = [
      "https://cache.nixos.org"
      "https://nix-community.cachix.org"
      # Pinax's binary cache, written only by its CI on main (docs/pinax.md).
      "https://dedsm-pinax.cachix.org"
    ];
    trusted-public-keys = [
      "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="
      "nix-community.cachix.org-1:mB9FSh9qf2dCimDSUo8Zy7bkq5CX+/rkCWyvRCYg3Fs="
      "dedsm-pinax.cachix.org-1:DPl6UdGwvhXgUAO+w1VDLhMCdMTpXi8ZgADNdqcTsfE="
    ];
  };

  # The 1Password CLI. The module copies `op` to /usr/local/bin, where it says
  # the app's CLI integration (Touch ID unlock) needs it, so don't also add the
  # package to home.packages: that copy would come first on the PATH. The app
  # itself is a cask, below.
  programs._1password = {
    enable = true;
    package = pkgs.unfree._1password-cli; # unfree (lib/pkgs.nix)
  };

  homebrew = {
    enable = true;
    global = {
      autoUpdate = false;
    };
    onActivation = {
      # Homebrew 5.x requires `--force-cleanup` for `brew bundle ... --cleanup` to
      # actually run; without it activation just prints usage and installs nothing.
      # nix-darwin doesn't pass it yet (see nix-darwin#1787 / PR #1789), so we inject
      # it via extraFlags to keep "zap" auto-removal working. NOTE: this will actively
      # uninstall (zap) any Homebrew package not declared above.
      cleanup = "zap";
      extraFlags = [ "--force-cleanup" ];
      autoUpdate = false;
      upgrade = false;
    };
    brews = [
      # Homebrew 6 refuses formulae from third-party taps unless trusted.
      {
        name = "cormacrelf/tap/dark-notify";
        trusted = true;
      }
    ];
    casks = [
      # Everyday apps, from casks rather than nixpkgs: they keep their own
      # auto-update, and 1Password's browser integration and biometric unlock
      # want a real /Applications install. Aerospace's app keys open
      # Firefox, Google Chrome and Slack by name.
      "1password"
      "docker-desktop"
      "figma"
      "firefox"
      "google-chrome"
      "slack"
      "spotify"
      "hyperkey"
      "keepingyouawake"
      "logi-options+"
      "middleclick"
      # Not in nixpkgs (proprietary, installs a privileged helper)
      "openvpn-connect"
    ];
  };

  # Basic Darwin defaults
  system.defaults = {
    # Left Control sends Globe after the Control/Fn swap (hosts/morgoth);
    # this stops a bare press from opening the emoji picker or dictation.
    hitoolbox.AppleFnUsageType = "Do Nothing";
    dock = {
      autohide = true;
      expose-group-apps = true;
    };
    screencapture = {
      location = "~/Downloads/";
    };
    spaces = {
      spans-displays = false;
    };
    finder = {
      AppleShowAllExtensions = true;
      CreateDesktop = false;
    };
    NSGlobalDomain = {
      AppleShowAllExtensions = true;
      AppleInterfaceStyleSwitchesAutomatically = true;
      AppleScrollerPagingBehavior = true;
      KeyRepeat = 4;
      "com.apple.keyboard.fnState" = true;
      "com.apple.trackpad.scaling" = 2.0;
      "com.apple.sound.beep.feedback" = 0;
    };

    WindowManager = {
      HideDesktop = true;
      StandardHideDesktopIcons = true;
    };

    trackpad = {
      TrackpadRightClick = true;
      Clicking = true;
      TrackpadThreeFingerDrag = false;
      TrackpadThreeFingerTapGesture = 2;
    };

    # Caps Lock is the hyper key, sending Control+Option+Command. No Shift:
    # AeroSpace binds the Shift combinations separately.
    CustomUserPreferences."com.knollsoft.Hyperkey" = {
      capsLockRemapped = 2;
      keyRemap = 1;
      hyperFlags = 1835008;
      launchOnLogin = true;
    };

    controlcenter = {
      BatteryShowPercentage = true;
      Bluetooth = true;
      Sound = true;
    };
  };

  # A copy, not a symlink into the store. Selecting it under Input Sources is
  # still done by hand.
  system.activationScripts.postActivation.text = ''
    install -m 0644 ${usAltgrIntl} "/Library/Keyboard Layouts/us-altgr-intl.keylayout"
  '';

  system.startup.chime = false;

  system.primaryUser = user;

  programs.zsh.enable = true;

  programs.gnupg.agent = {
    enable = true;
    enableSSHSupport = true;
  };

  # this is broken now so manually installing for now
  services.jankyborders = {
    enable = true;
    inactive_color = "0xffab387";
    active_color = "0xff1e1e2e";
    width = 2.0;
  };

  security.pam.services.sudo_local = {
    enable = true;
    touchIdAuth = true;
    reattach = true;
  };
}
