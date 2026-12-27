return {
  {
    "nvim-treesitter/nvim-treesitter",
    branch = "main",
    build = ":TSUpdate",
    lazy = false,
    dependencies = {
      { "nvim-treesitter/nvim-treesitter-textobjects", branch = "main" },
    },
    config = function()
      local treesitter = require("nvim-treesitter")
      treesitter.setup({ install_dir = vim.fn.stdpath("data") .. "/site" })
      vim.treesitter.language.register("json5", "jsonc")
      vim.api.nvim_create_autocmd("FileType", {
        group = vim.api.nvim_create_augroup("treesitter_highlight", { clear = true }),
        callback = function(event)
          local lang = vim.treesitter.language.get_lang(vim.bo[event.buf].filetype)
          if lang and vim.list_contains(treesitter.get_installed("parsers"), lang) then
            vim.treesitter.start(event.buf, lang)
          end
        end,
      })
      treesitter.install({
          "bash",
          "beancount",
          "c",
          "cmake",
          "cpp",
          "css",
          "diff",
          "dockerfile",
          "dot",
          "fennel",
          "fish",
          "git_rebase",
          "gitattributes",
          "gitcommit",
          "gitignore",
          "go",
          "gomod",
          "graphql",
          "hcl",
          "vimdoc",
          "html",
          "http",
          "java",
          "javascript",
          "jq",
          "json",
          "json5",
          "kotlin",
          "lua",
          "make",
          "nix",
          "perl",
          "proto",
          "python",
          "query",
          "rst",
          "rust",
          "sql",
          "swift",
          "terraform",
          "toml",
          "tsx",
          "typescript",
          "vim",
          "yaml",
      }, { max_jobs = 4 })
      require("nvim-treesitter-textobjects").setup({})
      for key, capture in pairs({
        af = "@function.outer",
        ["if"] = "@function.inner",
        ac = "@class.outer",
        ic = "@class.inner",
      }) do
        vim.keymap.set({ "x", "o" }, key, function()
          require("nvim-treesitter-textobjects.select").select_textobject(capture, "textobjects")
        end, { desc = capture })
      end
    end,
  }
}
