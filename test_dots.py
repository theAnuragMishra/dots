from contextlib import redirect_stderr, redirect_stdout
import errno
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import DEFAULT, patch


DOTS = Path(__file__).resolve().with_name("dots")


class DotsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.repo = self.home / "my dotfiles"
        self.repo.mkdir()
        self.config = self.repo / "links.toml"
        self.source = self.repo / "zshrc"
        self.source.write_text("original")
        self.dest = self.home / ".zshrc"
        self.configure({"zshrc": "~/.zshrc"})

    def configure(self, links):
        lines = [f"{json.dumps(k)} = {json.dumps(str(v))}" for k, v in links.items()]
        self.config.write_text("[links]\n" + "\n".join(lines) + "\n")

    def cli(self, *args, code=0, local=False, home=None):
        cmd = [DOTS] if local else [DOTS, "-c", self.config]
        result = subprocess.run(
            [*cmd, *args], cwd=self.repo if local else self.home,
            env=dict(os.environ, HOME=str(home or self.home)), capture_output=True, text=True,
        )
        output = result.stdout + result.stderr
        self.assertNotIn("Traceback", output)
        self.assertEqual(result.returncode, code, output)
        return output

    def test_file_in_real_directory_and_repeat_operations(self):
        parent = self.home / ".config" / "shell"
        parent.mkdir(parents=True)
        other = parent / "other"
        other.write_text("keep me")
        dest = parent / "my file"
        self.configure({"zshrc": "~/.config/shell/my file"})
        self.cli("link")
        self.assertEqual(dest.readlink(), self.source)
        self.assertIn("skip", self.cli("link"))
        self.cli("unlink")
        self.assertFalse(dest.is_symlink())
        self.assertIn("skip", self.cli("unlink"))
        self.assertEqual(other.read_text(), "keep me")
        self.assertEqual(self.source.read_text(), "original")

    def test_whole_directory_with_new_files(self):
        source = self.repo / "nvim"
        source.mkdir()
        (source / "lua").mkdir()
        self.configure({"nvim": "~/.config/nvim"})
        dest = self.home / ".config" / "nvim"
        self.cli("link", local=True)
        self.assertEqual(dest.readlink(), source)
        self.assertFalse((dest / "lua").is_symlink())
        (dest / "lua" / "new.lua").write_text("saved")
        self.cli("unlink", local=True)
        self.assertFalse(dest.is_symlink())
        self.assertTrue(dest.parent.is_dir())
        self.assertEqual((source / "lua" / "new.lua").read_text(), "saved")

    def test_selection_spaces_and_relative_paths(self):
        folder = self.repo / "kitty"
        folder.mkdir()
        source = folder / "kitty conf"
        source.touch()
        self.configure({"zshrc": "~/.zshrc", "kitty/kitty conf": "../out dir/my cfg"})
        dest = self.home / "out dir" / "my cfg"
        self.cli("link", "kitty/kitty conf", "typo", code=2)
        self.assertFalse(dest.parent.exists())
        self.cli("link", "kitty/kitty conf", "kitty/kitty conf")
        self.assertEqual(dest.readlink(), source)
        self.assertFalse(self.dest.is_symlink())
        self.cli("link")
        self.assertNotIn("kitty", self.cli("status", "zshrc"))
        self.cli("unlink", "kitty/kitty conf")
        self.assertFalse(dest.is_symlink())
        self.assertTrue(self.dest.is_symlink())

    def test_config_after_command_absolute_and_home_sources(self):
        sibling = self.home / "file with spaces"
        sibling.touch()
        self.configure({str(self.source): "~/.zshrc", "~/file with spaces": "local"})
        self.cli("link", "--config", self.config, local=True)
        self.assertEqual(self.dest.readlink(), self.source)
        self.assertEqual((self.repo / "local").readlink(), sibling)

    def test_symlink_in_home_path(self):
        actual = self.home / "var/home/user"
        actual.mkdir(parents=True)
        (self.home / "home").symlink_to("var/home")
        home = self.home / "home/user"
        dest = actual / ".zshrc"
        self.assertIn("would link", self.cli("link", "--dry-run", home=home))
        self.assertFalse(dest.is_symlink())
        self.cli("link", home=home)
        self.assertEqual(dest.readlink(), self.source)
        self.assertIn("correctly linked", self.cli("status", home=home))
        self.cli("unlink", home=home)
        self.assertFalse(dest.is_symlink())

    def test_symlinked_home_for_source_and_destination(self):
        home = self.home / "linked home"
        home.symlink_to(self.home)
        key = "~/my dotfiles/zshrc"
        self.configure({key: "~/.zshrc"})
        self.cli("link", key, home=home)
        self.assertEqual(self.dest.readlink(), self.source)
        self.assertIn("skip", self.cli("link", home=home))
        self.source.unlink()
        self.cli("unlink", home=home)
        self.assertFalse(self.dest.is_symlink())
        self.assertTrue(home.is_symlink())

    def test_symlinked_home_keeps_parent_checks(self):
        home = self.home / "linked home"
        home.symlink_to(self.home)
        (self.home / ".config").symlink_to(self.repo)
        self.configure({"zshrc": "~/.config/other"})
        self.assertIn("unsafe parent", self.cli("link", home=home, code=1))
        self.assertFalse((self.repo / "other").is_symlink())
        self.configure({"zshrc": str(home / ".zshrc")})
        self.assertIn("unsafe parent", self.cli("link", home=home, code=1))
        self.assertFalse(self.dest.is_symlink())

    def test_dangling_home_is_not_created(self):
        home = self.home / "linked home"
        home.symlink_to("missing")
        self.cli("link", home=home, code=2)
        self.assertFalse((self.home / "missing").exists())

    def test_dry_run(self):
        self.configure({"zshrc": "~/new/parent/file"})
        dest = self.home / "new" / "parent" / "file"
        preview = self.cli("link", "--dry-run")
        self.assertIn("would link", preview)
        self.assertIn("create parents", preview)
        self.assertFalse((self.home / "new").exists())
        self.cli("link")
        self.assertIn("would unlink", self.cli("unlink", "--dry-run"))
        self.assertTrue(dest.is_symlink())

    def test_status_and_conflicts(self):
        cases = {
            "good": "correctly linked", "absent": "not linked",
            "file": "conflicting file", "dir": "conflicting directory",
            "wrong": "incorrect symlink", "broken": "broken symlink",
            "missing": "missing source",
        }
        self.configure({key: f"~/{key}" for key in cases})
        for key in cases.keys() - {"missing"}:
            (self.repo / key).touch()
        (self.home / "good").symlink_to(self.repo / "good")
        (self.home / "file").write_text("keep")
        (self.home / "dir").mkdir()
        (self.home / "wrong").symlink_to(self.source)
        (self.home / "broken").symlink_to("unrelated")
        status = self.cli("status").splitlines()
        for key, state in cases.items():
            self.assertTrue(any(f"{key} -> {self.home / key}: {state}" in s for s in status), status)
        for command in ("link", "unlink"):
            for flags in (["--dry-run"], []):
                errors = self.cli(command, *flags, code=1)
                self.assertIn("no changes", errors)
                self.assertNotIn("failed during apply", errors)
                self.assertIn("conflicting file", errors)
                self.assertIn("conflicting directory", errors)
                self.assertIn("unrelated", errors)
                self.assertIn("incorrect symlink", errors)
        self.assertTrue((self.home / "good").is_symlink())
        self.assertFalse((self.home / "absent").is_symlink())
        self.assertEqual((self.home / "file").read_text(), "keep")
        self.assertEqual(list((self.home / "dir").iterdir()), [])
        self.assertEqual((self.home / "wrong").readlink(), self.source)
        self.assertEqual(os.readlink(self.home / "broken"), "unrelated")

    def test_existing_directory_never_merged(self):
        (self.repo / "nvim").mkdir()
        self.dest.mkdir()
        self.configure({"nvim": "~/.zshrc"})
        for command in ("link", "unlink"):
            self.assertIn("conflicting directory", self.cli(command, code=1))
            self.assertEqual(list(self.dest.iterdir()), [])

    def test_missing_source_blocks_batch_before_mkdir(self):
        self.configure({"zshrc": "~/new/file", "missing": "~/other"})
        self.assertIn("missing source", self.cli("link", code=1))
        self.assertFalse((self.home / "new").exists())
        self.cli("link", "zshrc")
        self.assertTrue((self.home / "new/file").is_symlink())

    def test_relative_and_absolute_dangling_matches(self):
        dest = self.home / "sub" / "file"
        dest.parent.mkdir()
        self.configure({"zshrc": "~/sub/file"})
        for target in (self.source, Path("../my dotfiles/zshrc")):
            self.source.touch()
            dest.symlink_to(target)
            self.assertIn("correctly linked", self.cli("status"))
            self.cli("link")
            self.assertEqual(dest.readlink(), target)
            self.source.unlink()
            status = self.cli("status")
            self.assertIn("broken symlink", status)
            self.assertIn("missing source", status)
            self.cli("link", code=1)
            self.cli("unlink")
            self.assertFalse(dest.is_symlink())

    def test_directory_suffix_on_file_target(self):
        for target in (f"{self.source}/", "my dotfiles/zshrc//", "my dotfiles/zshrc/."):
            with self.subTest(target=target):
                self.dest.unlink(missing_ok=True)
                os.symlink(target, self.dest)
                self.assertIn("broken symlink", self.cli("status"))
                self.cli("link", code=1)
                self.cli("unlink", "--dry-run", code=1)
                self.cli("unlink", code=1)
                self.assertEqual(os.readlink(self.dest), target)

    def test_directory_suffix_requires_known_directory(self):
        directory = self.repo / "nvim"
        directory.mkdir()
        self.configure({"nvim": "~/.zshrc"})
        target = "my dotfiles/nvim/"
        os.symlink(target, self.dest)
        self.assertIn("correctly linked", self.cli("status"))
        self.assertIn("skip", self.cli("link"))
        directory.rmdir()
        self.cli("unlink", code=1)
        self.assertEqual(os.readlink(self.dest), target)
        directory.mkdir()
        self.cli("unlink")
        self.assertFalse(self.dest.is_symlink())
        self.assertTrue(directory.is_dir())

    def test_different_target_even_if_same_inode(self):
        alias = self.home / "alias"
        alias.hardlink_to(self.source)
        self.dest.symlink_to(alias)
        self.cli("unlink", code=1)
        alias.unlink()
        alias.symlink_to(self.source)
        self.cli("unlink", code=1)
        self.assertEqual(self.dest.readlink(), alias)

    def test_symlink_before_dotdot_cannot_spoof_target(self):
        nested = self.repo / "nested"
        nested.mkdir()
        (self.home / "jump").symlink_to(nested)
        self.dest.symlink_to("jump/../my dotfiles/zshrc")
        self.assertFalse(self.dest.exists())
        self.cli("unlink", code=1)
        self.assertTrue(self.dest.is_symlink())
        self.configure({"zshrc": "~/jump/../file"})
        self.cli("link", code=2)
        self.assertFalse((self.home / "file").is_symlink())

    def test_unsafe_parents(self):
        outside = self.home / "outside"
        outside.mkdir()
        victim = outside / "file"
        victim.symlink_to(self.source)
        self.configure({"zshrc": "~/parent/file"})
        parent = self.home / "parent"
        for target in (outside, self.home / "nowhere", None):
            if target:
                parent.symlink_to(target)
            else:
                parent.touch()
            for command in ("link", "unlink", "status"):
                self.assertIn("unsafe parent", self.cli(command, code=1))
                self.assertEqual(victim.readlink(), self.source)
            parent.unlink()

    def test_invalid_mappings_even_with_selection(self):
        for links in (
            {"zshrc": "~/a", "other": self.home / "a"},
            {"zshrc": "~/a/b", "other": "~/a"},
            {"zshrc": "zshrc"},
            {"zshrc": self.repo},
            {"zshrc": "/"},
        ):
            with self.subTest(links=links):
                self.configure(links)
                self.cli("link", "zshrc", code=2)
                self.assertFalse((self.home / "a").exists())

    def test_macos_rejects_ambiguous_paths(self):
        dots = runpy.run_path(str(DOTS))
        (self.repo / "alias").symlink_to("../MANAGED")
        for links in (
            {"zshrc": "../File", "other": "../file"},
            {"zshrc": "../café", "other": "../cafe\u0301"},
            {"zshrc": "../Dir", "other": "../dir/nested"},
            {"nvim": "NVIM/inside"},
            {"zshrc": "../managed", "alias": "../copy"},
        ):
            with self.subTest(links=links), patch("sys.platform", "darwin"):
                self.configure(links)
                with self.assertRaises(ValueError):
                    dots["load"](self.config, [])

    def test_macos_unlink_still_requires_exact_target(self):
        dots = runpy.run_path(str(DOTS))
        link = dots["Link"]("zshrc", self.source, self.dest)
        self.dest.symlink_to(self.repo / "ZSHRC")
        with patch("sys.platform", "darwin"):
            with self.assertRaisesRegex(ValueError, "incorrect symlink"):
                dots["plan"](link, "unlink")
        self.assertTrue(self.dest.is_symlink())

    def test_parent_open_rejects_eloop(self):
        dots = runpy.run_path(str(DOTS))
        real_open = os.open

        def open_dir(name, flags, **kwargs):
            if name == "blocked":
                self.assertTrue(flags & os.O_NOFOLLOW)
                self.assertTrue(flags & os.O_DIRECTORY)
                raise OSError(errno.ELOOP, "symlink")
            return real_open(name, flags, **kwargs)

        link = dots["Link"]("zshrc", self.source, self.home / "blocked/file")
        with patch.object(os, "open", open_dir):
            with self.assertRaisesRegex(ValueError, "unsafe parent"):
                dots["plan"](link, "link")

    def test_directory_loops_and_aliases(self):
        a, b = self.repo / "a", self.repo / "b"
        a.mkdir()
        b.mkdir()
        (self.repo / "alias").symlink_to(a)
        for links in ({"a": "a/sub/link"}, {"alias": "a/sub/link"},
                      {"a": "b/to-a", "b": "a/to-b"}):
            self.configure(links)
            self.cli("link", code=2)
            self.assertEqual(list(a.iterdir()), [])
            self.assertEqual(list(b.iterdir()), [])

    def test_destination_is_also_source_under_alias(self):
        self.dest.symlink_to(self.source)
        (self.repo / "alias").symlink_to(self.home)
        self.configure({"zshrc": "~/.zshrc", "alias/.zshrc": "~/copy"})
        self.cli("unlink", "zshrc", code=2)
        self.assertEqual(self.dest.readlink(), self.source)

    def test_source_chain_crosses_managed_symlink(self):
        self.dest.symlink_to(self.source)
        (self.repo / "hop").symlink_to("../.zshrc")
        alias = self.repo / "alias"
        alias.symlink_to("hop")
        copy = self.home / "copy"
        copy.symlink_to(alias)
        self.configure({"alias": "~/copy", "zshrc": "~/.zshrc"})
        for args in (("link", "alias"), ("unlink", "--dry-run", "zshrc"),
                     ("unlink", "zshrc"), ("unlink",)):
            error = self.cli(*args, code=2)
            self.assertIn("alias", error)
            self.assertIn(str(self.dest), error)
            self.assertEqual(copy.read_text(), "original")
            self.assertEqual(self.dest.readlink(), self.source)

    def test_source_chain_crosses_managed_directory(self):
        folder = self.repo / "folder"
        folder.mkdir()
        (folder / "file").touch()
        managed = self.home / "managed"
        managed.symlink_to(folder)
        (self.repo / "bridge").symlink_to(managed)
        (self.repo / "alias").symlink_to("bridge/file")
        self.configure({"folder": "~/managed", "alias": "~/copy"})
        self.cli("unlink", "folder", code=2)
        self.assertEqual(managed.readlink(), folder)
        self.assertFalse((self.home / "copy").is_symlink())

    def test_independent_source_chain_is_allowed(self):
        (self.repo / "hop").symlink_to(self.source)
        alias = self.repo / "alias"
        alias.symlink_to("hop")
        self.configure({"alias": "~/copy", "zshrc": "~/.zshrc"})
        self.cli("link")
        self.cli("unlink", "zshrc")
        self.assertEqual((self.home / "copy").readlink(), alias)
        self.assertEqual((self.home / "copy").read_text(), "original")
        self.cli("unlink")
        self.assertEqual(alias.read_text(), "original")

    def test_oversized_name_blocks_batch(self):
        size = os.pathconf(self.home, "PC_NAME_MAX")
        (self.repo / "bad").touch()
        self.configure({"zshrc": "~/.zshrc", "bad": "~/new/" + "x" * (size + 1)})
        self.cli("link", code=1)
        self.assertFalse(self.dest.is_symlink())
        self.assertFalse((self.home / "new").exists())

    @unittest.skipIf(os.geteuid() == 0, "root can write to read-only directories")
    def test_unwritable_parent_blocks_batch(self):
        parent = self.home / "locked"
        parent.mkdir(mode=0o500)
        self.addCleanup(parent.chmod, 0o700)
        (self.repo / "other").touch()
        self.configure({"zshrc": "~/.zshrc", "other": "~/locked/nested/file"})
        self.assertIn("cannot write", self.cli("link", "--dry-run", code=1))
        self.cli("link", code=1)
        self.assertFalse(self.dest.is_symlink())

    def test_removing_mapping_does_not_unlink(self):
        self.cli("link")
        self.configure({})
        self.cli("unlink")
        self.assertEqual(self.dest.readlink(), self.source)

    def test_new_link_counts_toward_symlink_limit(self):
        limit = 32 if sys.platform == "darwin" else 40
        for i in range(1, limit + 1):
            (self.repo / f"hop{i}").symlink_to(f"hop{i - 1}" if i > 1 else "zshrc")
        allowed = f"hop{limit - 1}"
        too_deep = f"hop{limit}"
        self.configure({allowed: "~/new/ok", too_deep: "~/.zshrc"})

        for flags in (["--dry-run"], []):
            output = self.cli("link", *flags, code=1)
            self.assertIn("symlink limit", output)
            self.assertIn("no changes made", output)
            self.assertFalse((self.home / "new").exists())
            self.assertFalse(self.dest.is_symlink())

        self.cli("link", allowed)
        self.assertEqual((self.home / "new/ok").read_text(), "original")
        self.dest.symlink_to(self.repo / too_deep)
        self.cli("unlink")
        self.assertFalse(self.dest.is_symlink())
        self.assertTrue((self.repo / too_deep).is_symlink())

    def test_repeated_parent_symlink_counts_each_hop(self):
        limit = 32 if sys.platform == "darwin" else 40
        (self.repo / "here").symlink_to(".")
        self.configure({"here/" * limit + "zshrc": "~/.zshrc"})
        self.assertIn("symlink limit", self.cli("link", code=1))
        self.assertFalse(self.dest.is_symlink())

    def test_symlink_loops(self):
        self.dest.symlink_to(self.dest)
        self.assertIn("broken symlink", self.cli("status"))
        self.cli("unlink", code=1)
        self.assertTrue(self.dest.is_symlink())
        self.dest.unlink()
        self.source.unlink()
        self.source.symlink_to(self.source)
        self.cli("link", code=1)
        self.assertFalse(self.dest.is_symlink())

    def test_config_errors(self):
        for data in ("", "[wrong]", "[links]\na=2", "[links]\na='b'\na='c'",
                     "[links]\na=''", "[links]\na.b='c'", "[links"):
            self.config.write_text(data)
            self.cli("link", code=2)

    def test_recheck_before_apply(self):
        dots = runpy.run_path(str(DOTS))
        link = dots["Link"]("zshrc", self.source, self.dest)
        dots["plan"](link, "link")
        self.dest.write_text("keep")
        with self.assertRaises(FileExistsError):
            dots["apply"](link, "link")
        self.assertEqual(self.dest.read_text(), "keep")
        self.dest.unlink()
        self.dest.symlink_to(self.source)
        dots["plan"](link, "unlink")
        self.dest.unlink()
        self.dest.symlink_to("unrelated")
        with self.assertRaises(ValueError):
            dots["apply"](link, "unlink")
        self.assertEqual(os.readlink(self.dest), "unrelated")

    def test_partial_apply_and_retry(self):
        dots = runpy.run_path(str(DOTS))
        keys = ["skip", "first", "second", "third"]
        for key in keys:
            (self.repo / key).touch()
        self.configure({key: self.home / key for key in keys})

        for command, syscall in (("link", "symlink"), ("unlink", "unlink")):
            with self.subTest(command=command):
                self.cli("unlink")
                self.cli("link", *(["skip"] if command == "link" else keys[1:]))
                errors = StringIO()
                with (
                    patch("sys.argv", ["dots", "-c", str(self.config), command]),
                    patch.object(os, syscall, wraps=getattr(os, syscall),
                                 side_effect=[DEFAULT, PermissionError("write denied")]),
                    redirect_stdout(StringIO()), redirect_stderr(errors),
                ):
                    self.assertEqual(dots["main"](), 1)
                message = errors.getvalue()
                self.assertIn("second ->", message)
                self.assertIn("write denied", message)
                self.assertIn(f"{command} failed during apply", message)
                self.assertIn("1/3 symlink changes completed", message)
                self.assertIn("rerun the same command", message)
                self.assertEqual((self.home / "first").is_symlink(), command == "link")
                for key in ("second", "third"):
                    self.assertEqual((self.home / key).is_symlink(), command == "unlink")
                self.cli(command)
                for key in keys:
                    self.assertEqual((self.home / key).is_symlink(), command == "link")

    def test_parent_swapped_before_apply(self):
        dots = runpy.run_path(str(DOTS))
        parent = self.home / "subdir"
        parent.mkdir()
        link = dots["Link"]("zshrc", self.source, parent / "file")
        link.dest.symlink_to(self.source)
        dots["plan"](link, "unlink")
        moved = parent.rename(self.home / "moved")
        parent.symlink_to(moved)
        with self.assertRaises(ValueError):
            dots["apply"](link, "unlink")
        self.assertEqual((moved / "file").readlink(), self.source)


if __name__ == "__main__":
    unittest.main()
