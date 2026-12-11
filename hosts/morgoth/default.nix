# morgoth: macOS with Aerospace. Everything specific to this machine: which
# dedsm system modules it runs and its user's Home Manager config. Built by
# darwinHost.mkDarwinHost in flake.nix, which also sets the user's home path.
{
  dedsm.aerospace.enable = true;

  home-manager.users.david = {
    imports = [ ../../users/david/darwin.nix ];
    programs.git.includes = [
      # Glopros work: commit as daviddesousa@glopros.com. The key is the
      # personal one from shared.nix, whose UID list carries that address, so
      # the signature verifies against the commit email; signing is restated
      # so these repos stay signed whatever the global default becomes.
      {
        condition = "gitdir:~/Develop/Glopros/";
        contents = {
          user = {
            email = "daviddesousa@glopros.com";
            signingkey = "8655217C8614EB611CF2259DF287187DBA42E303";
          };
          commit.gpgsign = true;
          tag.gpgsign = true;
        };
      }
      {
        path = "~/Develop/Carv/.gitconfig";
        condition = "gitdir:~/Develop/Carv/";
      }
    ];
    # Control and Fn (Globe) swapped on the built-in keyboard, as System
    # Settings > Keyboard > Modifier Keys stores it (`0-0-0` is the built-in
    # keyboard's vendor-product; copied from `defaults -currentHost read -g`).
    # Not nix-darwin's system.keyboard: that writes the hidutil table, which
    # Hyperkey replaces with its own Caps Lock entry whenever it starts, and
    # which also reached the MX Keys, whose Fn never leaves the keyboard, so
    # its Control key went dead. Fn arrives as 0xFF0100000003 here, not the
    # 0xFF00000003 nix-darwin remaps. macOS applies this when the keyboard
    # attaches, so a change takes a logout to show.
    #
    # Also right Command as right Option, i.e. AltGr for us-altgr-intl's
    # accents and dead keys. System Settings can't set that (its Command
    # entry covers both keys), but the entry is a plain list of pairs.
    #
    # Each external keyboard gets its own entry, keyed by vendor-product-0.
    # Declaring one replaces whatever System Settings stored for it.
    targets.darwin.currentHostDefaults.NSGlobalDomain =
      let
        map = src: dst: {
          HIDKeyboardModifierMappingSrc = src;
          HIDKeyboardModifierMappingDst = dst;
        };
        fnTopCase = 1095216660483; # 0xFF00000003
        fnVendor = 280379760050179; # 0xFF0100000003
        leftControl = 30064771296; # 0x7000000E0
        leftOption = 30064771298; # 0x7000000E2
        leftCommand = 30064771299; # 0x7000000E3
        rightControl = 30064771300; # 0x7000000E4
        rightOption = 30064771302; # 0x7000000E6
        rightCommand = 30064771303; # 0x7000000E7
        # Right Command as AltGr, the same entry on both keyboards.
        altGr = map rightCommand rightOption;
      in
      {
        "com.apple.keyboard.modifiermapping.0-0-0" = [
          (map fnTopCase rightControl)
          (map fnVendor leftControl)
          (map leftControl fnTopCase)
          (map rightControl fnTopCase)
          altGr
        ];
        # Logitech MX Keys S over Bluetooth, keyed vendor-product-0
        # (1133 = 0x046d, 45944 = 0xb378). Only AltGr: its Fn never leaves
        # the keyboard, so the Control/Fn swap must stay off it.
        "com.apple.keyboard.modifiermapping.1133-45944-0" = [ altGr ];
        # Das Keyboard over USB (9456 = 0x24f0, 320 = 0x0140). A PC layout,
        # so the left Alt and Super (Windows) keys are swapped to put Command
        # beside the space bar, as on a Mac. The right-hand keys stay as they
        # are.
        "com.apple.keyboard.modifiermapping.9456-320-0" = [
          (map leftOption leftCommand)
          (map leftCommand leftOption)
        ];
      };
    dedsm.zsh.extraInit = ''
      eval "$(/opt/homebrew/bin/brew shellenv)"
      eval "$(docker completion zsh)"
    '';
  };
}
