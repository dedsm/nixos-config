# david on NixOS hosts.
{ pkgs, ... }:
{
  imports = [ ./shared.nix ];

  dedsm = {
    dms.enable = true;
    linux-desktop.enable = true;
    antigravity.enable = true;
  };

  services.kdeconnect = {
    enable = true;
    indicator = true;
  };

  home.stateVersion = "22.05";

  # In addition to shared.nix's packages.
  home.packages = with pkgs; [
    gnome-themes-extra
    adwaita-icon-theme
    gnome-calculator
    nautilus
    eog
    evince
    wl-clipboard
    moonlight-qt
    playerctl
    gimp
    scrot
    grobi
    chromium
    libreoffice
    ffmpeg
    vlc
    ntfs3g
    kubernetes-helm
    digikam
    exiftool
    wireshark
    pavucontrol
    pamixer
    simple-scan # xsane went with GTK 2 in 26.11
    imagemagick
    slurp
    grim
    pkgs.unstable.restream
    pkgs.unfree._1password-cli # unfree (lib/pkgs.nix)
  ];
}
