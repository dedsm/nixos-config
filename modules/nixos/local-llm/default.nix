# A local OpenAI-compatible model server, for Hex and anything else on this
# machine. Requests name a model from models.json, which loads on demand and
# sleeps when idle. See docs/local-llm.md.
{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.dedsm.localLlm;

  models = lib.importJSON ./models.json;

  # A file from the model's repo at its pinned commit.
  fetchFile =
    model: file: hash:
    pkgs.fetchurl {
      name = file;
      url = "https://huggingface.co/${model.repo}/resolve/${model.rev}/${file}";
      inherit hash;
    };

  modelFile = model: fetchFile model model.file model.hash;

  # The multimodal projector that lets a vision model read images, pinned to
  # the same commit as the model. Optional: a text-only model has none.
  mmprojPreset =
    model:
    lib.optionalAttrs (model ? mmproj) {
      mmproj = "${fetchFile model model.mmproj.file model.mmproj.hash}";
    };

  # llama.cpp 1.2.0's Vulkan backend builds shaderc from source and downloads it
  # during the build, which the sandbox blocks. This gives it nixpkgs' sources
  # instead, laid out like shaderc's utils/git-sync-deps would. Same change as
  # https://github.com/NixOS/nixpkgs/pull/605331: once `unstable` has that, the
  # module stops using this and warns on every rebuild that it can be removed.
  shadercSources = pkgs.runCommand "llama-cpp-shaderc-sources" { } ''
    cp -r --no-preserve=mode ${pkgs.unstable.shaderc.src} $out
    ln -s ${pkgs.unstable.glslang.src} $out/third_party/glslang
    ln -s ${pkgs.unstable.spirv-tools.src} $out/third_party/spirv-tools
    ln -s ${pkgs.unstable.spirv-headers.src} $out/third_party/spirv-headers
  '';

  # Whether unstable's package already sets the flag, so the override is obsolete.
  shadercFixed = lib.any (lib.hasInfix "GGML_VULKAN_SHADERC_SOURCE_DIR") pkgs.unstable.llama-cpp-vulkan.cmakeFlags;

  llamaCpp =
    if shadercFixed then
      pkgs.unstable.llama-cpp-vulkan
    else
      pkgs.unstable.llama-cpp-vulkan.overrideAttrs (oldAttrs: {
        # shaderc and its dependencies generate sources with Python.
        nativeBuildInputs = oldAttrs.nativeBuildInputs ++ [ pkgs.unstable.python3 ];
        cmakeFlags = oldAttrs.cmakeFlags ++ [
          (lib.cmakeFeature "GGML_VULKAN_SHADERC_SOURCE_DIR" "${shadercSources}")
        ];
      });
in
{
  options.dedsm.localLlm.enable = lib.mkEnableOption "the local model server";

  config = lib.mkIf cfg.enable {
    warnings = lib.optional shadercFixed "dedsm.localLlm: unstable's llama-cpp-vulkan now provides shaderc's sources itself (nixpkgs#605331). Remove the unused override from modules/nixos/local-llm and its note in docs/local-llm.md.";

    services.llama-cpp = {
      enable = true;
      # The Vulkan build, for the iGPU. From unstable because that's the version
      # the router mode was tested on here.
      package = llamaCpp;
      # llama-server's command-line flags, one attribute each.
      settings = {
        # Loopback only: modules/nixos/core turns the firewall off.
        host = "127.0.0.1";
        # Not the module's 8080, which development servers tend to want.
        port = 8012;
        # The router's model list. Since 26.11 the module takes the INI file
        # itself rather than an attrset; this is the same toINI the 26.05 module
        # ran on it.
        models-preset = pkgs.writeText "llama-models.ini" (
          lib.generators.toINI { } (
            lib.mapAttrs (
              _: model: model.preset // { model = "${modelFile model}"; } // mmprojPreset model
            ) models
          )
        );
        models-max = 2;
        # Frees a model after 4 hours unused. Long, because the first request
        # after that waits for the load, which is 4 s for a 5 GB model.
        sleep-idle-seconds = 14400;
      };
    };

    systemd.services.llama-cpp.environment = {
      # The router fails to start if it can't check for a Hugging Face cache
      # under $HOME. This is the module's StateDirectory.
      HOME = "/var/lib/llama-cpp";
      # Mesa's shader cache, in the module's CacheDirectory.
      XDG_CACHE_HOME = "/var/cache/llama-cpp";
    };
  };
}
