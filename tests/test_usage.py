# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""What the project uses: audit, and advisories --used."""

import hashlib
import json
import os
from unittest import mock

import depbook
from tests.support import DECISION, ProjectTest, feed_advisory, osv_advisory

WRAPPER = (
    "distributionUrl=https\\://services.gradle.org/distributions/gradle-9.9.4-bin.zip\n"
    f"distributionSha256Sum={'0' * 64}\n"
)


class Usage(ProjectTest):
    """What the project's files say, and audit's verdict on it."""

    def file(self, name, text):
        depbook.write(self.project.parent / name, text if isinstance(text, str) else json.dumps(text))

    def usage(self):
        return depbook.read_usage(self.project, depbook.load_config(self.project))

    def declared(self):
        return {(each.key, each.spec) for each in self.usage().declared}

    def locked(self, ecosystem):
        return {
            (key, version)
            for name, _, versions in self.usage().locks
            if name == ecosystem
            for key, each in versions.items()
            for version in each
        }

    def test_package_json(self):
        self.file(
            "package.json",
            {
                "name": "app",
                "dependencies": {"a": "^1.4.0", "@s/lib": "workspace:*", "x": "npm:real@^2"},
                "devDependencies": {"b": "github:o/b"},
            },
        )
        self.file("packages/lib/package.json", {"name": "@s/lib", "dependencies": {"app": "*"}})
        self.file("node_modules/z/package.json", {"dependencies": {"z": "1"}})
        self.assertEqual(self.declared(), {("npm/a", "^1.4.0"), ("npm/real", "^2"), ("npm/b", "github:o/b")})

    def test_npm_lock_files(self):
        expected = {("npm/a", "1.4.1"), ("npm/@s/b", "2.0.0")}
        for name, text in {
            "package-lock.json": {
                "packages": {
                    "": {"name": "app"},
                    "node_modules/a": {"version": "1.4.1"},
                    "node_modules/a/node_modules/@s/b": {"version": "2.0.0"},
                    "node_modules/lib": {"link": True},
                    "lib": {"version": "0"},
                }
            },
            "npm-shrinkwrap.json": {
                "dependencies": {"a": {"version": "1.4.1", "dependencies": {"@s/b": {"version": "2.0.0"}}}}
            },
            "yarn.lock": '# yarn lockfile v1\n\n\na@^1.4.0, a@~1.4.1:\n  version "1.4.1"\n  dependencies:\n'
            '    "@s/b" "^2"\n\n"@s/b@^2":\n  version "2.0.0"\n',
            "sub/yarn.lock": '__metadata:\n  version: 8\n\n"a@npm:^1.4.0":\n  version: 1.4.1\n  resolution: "a@npm:1.4.1"\n\n'
            '"x@npm:@s/b@^2":\n  version: 2.0.0\n  resolution: "@s/b@npm:2.0.0"\n\n'
            '"app@workspace:.":\n  version: 0.0.0-use.local\n  resolution: "app@workspace:."\n',
            "pnpm-lock.yaml": "lockfileVersion: '9.0'\n\npackages:\n\n  '@s/b@2.0.0':\n    resolution: {integrity: x}\n\n"
            "  a@1.4.1:\n    engines: {node: '>=1'}\n\nsnapshots:\n\n  zzz@9.9.9(a@1.4.1):\n",
            "old/pnpm-lock.yaml": "packages:\n\n  /@s/b/2.0.0_a@1.4.1:\n    dev: true\n\n  /a@1.4.1(x@1.0.0):\n    dev: true\n",
        }.items():
            self.file(name, text)
            self.assertEqual(self.locked("npm"), expected, name)
            (self.project.parent / name).unlink()

    def test_python(self):
        self.file(
            "pyproject.toml",
            """
[project]
name = "My_App"
dependencies = ["A[fast]>=1.4,<2; python_version > '3'", "b", "c @ git+https://github.com/o/c"]
optional-dependencies = { all = ["my-app[fast]"] }
[build-system]
requires = ["hatchling==1.27.0"]
[dependency-groups]
dev = ["ruff", { include-group = "docs" }]
[tool.poetry.dependencies]
python = "^3.12"
d = { version = "^2.0", extras = ["x"] }
""",
        )
        self.assertEqual(
            self.declared(),
            {
                ("pypi/a", ">=1.4,<2"),
                ("pypi/b", None),
                ("pypi/c", "git+https://github.com/o/c"),
                ("pypi/hatchling", "==1.27.0"),
                ("pypi/ruff", None),
                ("pypi/d", "^2.0"),
            },
        )
        self.file(
            "uv.lock",
            '[[package]]\nname = "my-app"\nversion = "1"\nsource = { editable = "." }\n'
            '[[package]]\nname = "a"\nversion = "1.4.1"\nsource = { registry = "x" }\n',
        )
        self.file("pylock.toml", '[[packages]]\nname = "b"\nversion = "2"\n')
        self.assertEqual(self.locked("pypi"), {("pypi/a", "1.4.1"), ("pypi/b", "2")})

    def test_requirements(self):
        self.file("requirements-dev.txt", "# tools\na==1.4.1 \\\n    --hash=sha256:00\nb==2 --hash=sha256:01  # why\n")
        self.assertEqual(self.declared(), {("pypi/a", "==1.4.1"), ("pypi/b", "==2")})
        self.assertEqual(self.locked("pypi"), {("pypi/a", "1.4.1"), ("pypi/b", "2")})
        self.file("requirements-dev.txt", "-r more/base.txt\n--index-url https://x\n-e .\na==1.4.1\ngit+https://x/y\n")
        self.file("more/base.txt", "c>=1\n")
        usage = self.usage()
        self.assertEqual(self.declared(), {("pypi/a", "==1.4.1"), ("pypi/c", ">=1")})
        self.assertEqual(usage.locks, [])  # without hashes pip may bring more
        self.assertEqual(usage.notes, ["requirements-dev.txt: not from the registry: git+https://x/y"])
        self.file("requirements-dev.txt", "")
        self.file("requirements.in", "a\n")
        self.file("requirements.txt", "a==1.4.1\nz==3  # via a\n")
        self.assertEqual(self.declared(), {("pypi/a", None)})
        self.assertEqual(self.locked("pypi"), {("pypi/a", "1.4.1"), ("pypi/z", "3")})

    def test_gradle_files(self):
        self.file("gradle.properties", "asmVersion=9.10\n")
        self.file(
            "build.gradle.kts",
            """
plugins {
    kotlin("jvm") version "2.5.0"
    id("com.x.plugin") version "1.0" apply false
    id("java-library")
}
val nettyVersion = "4.1.1"
dependencies {
    implementation("g:a:1.4.1")  // "g:commented:1"
    /* "g:commented:2" */
    implementation(platform("g:bom:1"))
    "runtimeOnly"("g:from-bom")
    implementation("io.netty:netty:$nettyVersion") { exclude(group = "g", module = "excluded") }
    implementation("org.ow2.asm:asm:${asmVersion}")
    implementation(project(":lib"))
    testImplementation(kotlin("test"))
    implementation(libs.guava)
}
tasks.register("all") { dependsOn("app:sub:build") }
configurations.all { resolutionStrategy { force("g:forced:3.0") } }
""",
        )
        self.file(
            "lib/build.gradle",
            """
dependencies {
    implementation 'g:groovy:1.0@jar'
    api group: 'g', name: 'map', version: '2.0'
}
""",
        )
        self.file(
            "gradle/libs.versions.toml",
            '[versions]\nguava = { strictly = "33.0" }\n[libraries]\n'
            'guava = { module = "com.google.guava:guava", version.ref = "guava" }\nshort = "g:short:1.1"\n'
            '[plugins]\nspring = { id = "org.spring", version = "3.0" }\n',
        )
        self.file("gradle/wrapper/gradle-wrapper.properties", WRAPPER)
        self.assertEqual(
            self.declared(),
            {
                ("maven/org.jetbrains.kotlin/kotlin-gradle-plugin", "2.5.0"),
                ("maven/com.x.plugin/com.x.plugin.gradle.plugin", "1.0"),
                ("maven/g/a", "1.4.1"),
                ("maven/g/bom", "1"),
                ("maven/g/from-bom", None),
                ("maven/io.netty/netty", "4.1.1"),
                ("maven/org.ow2.asm/asm", "9.10"),
                ("maven/org.jetbrains.kotlin/kotlin-test", None),
                ("maven/g/forced", "3.0"),
                ("maven/g/groovy", "1.0"),
                ("maven/g/map", "2.0"),
                ("maven/com.google.guava/guava", "33.0"),
                ("maven/g/short", "1.1"),
                ("maven/org.spring/org.spring.gradle.plugin", "3.0"),
                ("generic/gradle", "9.9.4"),
            },
        )
        self.assertEqual(self.usage().gradle_blocked, [])

    def gradle_project(self, dependency="g:a", versions="~1.4.0"):
        self.file("settings.gradle.kts", "")
        self.file("build.gradle.kts", f'dependencies {{ implementation("{dependency}") }}')
        self.file("gradle/wrapper/gradle-wrapper.properties", WRAPPER)
        self.file("gradle/wrapper/gradle-wrapper.jar", "jar")
        self.sources["gradle-9.9.4-wrapper.jar.sha256"] = hashlib.sha256(b"jar").hexdigest()
        self.decide(DECISION.replace("~1.4.0", "9.9.4"), "generic/gradle")
        self.decide(DECISION.replace("~1.4.0", versions), "maven/g/a")

    def gradle_says(self, *found):
        patch = mock.patch.object(depbook, "run_gradle", return_value=[("build", str(self.project.parent), ""), *found])
        self.addCleanup(patch.stop)
        return patch.start()

    def test_gradle_says_the_version_that_counts(self):
        self.gradle_project()
        run = self.gradle_says(("library", "g:a", "1.4.1"), ("plugin", "g:deep", "1"), ("direct", "g:a", ""))
        code, output = self.run_command("audit")
        self.assertEqual(code, depbook.OK, output)
        self.assertIn("2 declared, 1 more come with them", output)
        run.return_value[1] = ("library", "g:a", "1.6.0")  # raised by a conflict
        self.assertIn("maven/g/a@1.6.0: Not approved", self.run_command("audit")[1])
        run.return_value.append(("unresolved", "g:gone:1", "runtimeClasspath"))
        self.assertIn("UNSURE Gradle couldn't resolve g:gone:1", self.run_command("audit")[1])
        self.decide(DECISION.replace("approved", "rejected"), "maven/g/deep")
        self.assertIn("maven/g/deep: Rejected here, but another package brings it in", self.run_command("audit")[1])

    def shipped(self, *releases, configuration="runtimeClasspath", folder=""):
        """What Gradle says of a classpath and of all that is on it."""
        where = str(self.project.parent / folder)
        lines = [("classpath", configuration, "", where)]
        for name, version in releases:
            lines.append(("library", name, version, where, configuration))
        return lines

    def uses(self):
        """{package@version: whether it is used at runtime} from advisories --used."""
        output = self.run_command("advisories", "--used", "--output", "json")[1]
        told = json.loads(output[output.index("{") :])  # after what goes to stderr
        return {f"{each['package']}@{each['version']}": each["runtime"] for each in told["packages"]}

    def test_what_is_on_a_runtime_classpath(self):
        self.gradle_project()
        self.file(".github/workflows/x.yml", "jobs:\n  a:\n    steps:\n      - uses: o/act@v1\n")
        self.file("package-lock.json", {"packages": {"node_modules/n": {"version": "1.0.0", "dev": True}}})
        tool = ("plugin", "g:tool", "1", str(self.project.parent))
        run = self.gradle_says(
            *self.shipped(("g:a", "1.4.1")),
            *self.shipped(("g:junit", "5"), configuration="testRuntimeClasspath"),
            *self.shipped(("g:it", "1"), configuration="integrationTestRuntimeClasspath"),
            *self.shipped(("g:src", "1"), folder="buildSrc"),
            tool,
        )
        told = self.uses()
        self.assertEqual(
            {name: told[name] for name in told if name.startswith("maven:")},
            {"maven:g:a@1.4.1": True, "maven:g:junit@5": False, "maven:g:it@1": False, "maven:g:src@1": False}
            | {"maven:g:tool@1": False},
        )
        self.assertIsNone(told["npm:n@1.0.0"])
        self.assertIs(next(use for name, use in told.items() if name.startswith("github:o/act")), False)
        # Something is missing there, or nothing is called so: then nobody can say that the rest doesn't ship
        run.return_value.append(("unresolved", "g:gone:1", "runtimeClasspath"))
        self.assertEqual((self.uses()["maven:g:a@1.4.1"], self.uses()["maven:g:tool@1"]), (True, None))
        run.return_value[:] = [("build", str(self.project.parent), ""), tool]
        self.assertIsNone(self.uses()["maven:g:tool@1"])

    def test_a_configuration_of_ones_own_may_ship(self):
        """An application server that is unpacked into the image is on no runtimeClasspath."""
        self.gradle_project()
        self.gradle_says(
            *self.shipped(("g:a", "1.4.1")),
            *self.shipped(("g:server", "1"), configuration="server"),
            *self.shipped(("g:a", "1.4.1"), ("g:gen", "1"), configuration="generator"),
            *self.shipped(("g:api", "1"), configuration="compileClasspath"),
        )
        told = self.uses()
        self.assertEqual(
            [told[f"maven:g:{name}"] for name in ("a@1.4.1", "server@1", "gen@1", "api@1")], [True, None, None, False]
        )
        depbook.write(
            self.project / "config.toml", 'group = "work"\ngradle_runtime = ["server"]\ngradle_build = ["generator"]\n'
        )
        told = self.uses()
        self.assertEqual([told[f"maven:g:{name}"] for name in ("server@1", "gen@1")], [True, False])

    def test_common_plugins_have_configurations_that_nobody_ships(self):
        self.gradle_project()
        names = [
            "implementationDependenciesMetadata",
            "kapt",
            "kaptClasspath_kaptKotlin",
            "koverJvmAgent",
            "developmentOnly",
            "gspCompile",
        ]
        lines = [self.shipped((f"g:{name}", "1"), configuration=name) for name in [*names, "shadow", "console"]]
        where = str(self.project.parent)
        self.gradle_says(
            *self.shipped(("g:a", "1.4.1")),
            *(line for some in lines for line in some),
            ("unresolved", "g:gone:1", "koverJvmReporter", where, "library"),
            ("unresolved", "g:gone:1", "runtimeClasspath", str(self.project.parent / "buildSrc"), "library"),
            ("unresolved", "g:gone:1", "classpath", where, "plugin"),
        )
        told = self.uses()
        self.assertEqual([told[f"maven:g:{name}@1"] for name in names], [False] * len(names))
        self.assertEqual([told[f"maven:g:{name}@1"] for name in ("shadow", "console")], [None, None])

    def test_what_gradle_could_not_resolve_is_named(self):
        self.gradle_project()
        where = str(self.project.parent)
        gone = [("unresolved", "g:gone:1", "server", str(self.project.parent / name), "library") for name in ("x", "y")]
        marker = ("plugin", "p:p.gradle.plugin", "1", where)
        self.gradle_says(*self.shipped(("g:b", "1")), ("plugin", "g:a", "1.6.0", where), marker, *gone)
        output = self.run_command("audit")[1]
        self.assertIn("perhaps used at runtime: Gradle couldn't resolve all of its configuration server", output)
        self.assertEqual(output.count("UNSURE Gradle couldn't resolve g:gone:1"), 1)
        output = self.run_command("advisories", "--used", "--output", "json")[1]
        told = json.loads(output[output.index("{") :])
        self.assertEqual(told["runtime_gaps"], ["Gradle couldn't resolve all of its configuration server"])
        self.assertTrue(all("configurations" in each for each in told["packages"]))
        self.assertIs(self.uses()["maven:p:p.gradle.plugin@1"], False)  # it has no code
        self.run_command("config", "gradle_build=server")
        self.assertIs(self.uses()["maven:g:a@1.6.0"], False)
        self.assertNotIn("no library in a configuration", self.run_command("advisories", "--used")[1])

    def test_a_gap_that_the_project_accepts(self):
        self.gradle_project()
        where = str(self.project.parent)
        gone = ("unresolved", "g:gone:1", "koverJvmAgent", where, "library")
        run = self.gradle_says(*self.shipped(("g:a", "1.4.1")), gone)
        self.assertEqual(self.run_command("audit")[0], depbook.UNSURE)
        self.run_command("config", "gradle_gaps=koverJvmAgent")
        code, output = self.run_command("audit")
        self.assertEqual(code, depbook.OK, output)
        self.assertIn("Accepted in gradle_gaps: Gradle couldn't resolve g:gone:1 (koverJvmAgent)", output)
        self.assertIn("1 accepted in gradle_gaps", self.run_command("advisories", "--used", "--open")[1])
        run.return_value.append(("unresolved", "g:new:1", "testRuntimeClasspath", where, "library"))  # a new one counts
        code, output = self.run_command("audit")
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("UNSURE Gradle couldn't resolve g:new:1", output)
        run.return_value[-2:] = []
        self.assertIn("misses nothing in a configuration koverJvmAgent", self.run_command("advisories", "--used")[1])

    def test_a_gap_in_what_may_ship_is_never_accepted(self):
        self.gradle_project()
        gone = ("unresolved", "g:gone:1", "server", str(self.project.parent), "library")
        self.gradle_says(*self.shipped(("g:a", "1.4.1")), gone)
        self.run_command("config", "gradle_gaps=server")
        code, output = self.run_command("audit")
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("gradle_gaps takes it once gradle_build names it too", output)
        self.run_command("config", "gradle_build=server")
        self.assertEqual(self.run_command("audit")[0], depbook.OK)
        for wrong in (["gradle_gaps=runtimeClasspath"], ["gradle_gaps=server", "gradle_runtime=server"]):
            code, output = self.run_command("config", *wrong)
            self.assertEqual(code, depbook.UNSURE)
            self.assertIn("gets into the product", output)

    def test_a_setting_that_sorts_nothing_is_told(self):
        self.gradle_project()
        self.gradle_says(*self.shipped(("g:a", "1.4.1")), *self.shipped(("g:s", "1"), configuration="server"))
        self.run_command("config", "gradle_runtime=server", "gradle_runtime=sever")
        output = self.run_command("advisories", "--used")[1]
        self.assertIn("no library in a configuration sever,", output)
        self.assertNotIn("configuration server,", output)
        code, output = self.run_command("config", "gradle_runtime=server,agent")
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("takes one name each time", output)

    def test_an_unsorted_configuration_is_named(self):
        self.gradle_project()
        self.gradle_says(*self.shipped(("g:b", "1")), *self.shipped(("g:a", "1.6.0"), configuration="server"))
        self.assertIn("perhaps used at runtime: in Gradle's configuration server", self.run_command("audit")[1])

    def test_audit_says_what_is_on_no_runtime_classpath(self):
        self.gradle_project()
        where = str(self.project.parent)
        self.gradle_says(*self.shipped(("g:a", "1.4.1")), ("plugin", "g:a", "1.0", where))
        code, output = self.run_command("audit")
        self.assertEqual(code, depbook.NO)  # a plugin runs code as well
        self.assertRegex(output, r"maven/g/a@1\.0: Not approved.*It is not used at runtime")

    def stats_rows(self):
        return [" ".join(line.split()) for line in self.run_command("stats")[1].splitlines()]

    def test_stats_goes_by_what_gradle_said_the_last_time(self):
        self.gradle_project()
        rows = self.stats_rows()
        self.assertIn("direct, not approved ?", rows)  # not 0: nobody knows the version
        self.assertIn("maven 1 1 ?", rows)
        run = self.gradle_says(*self.shipped(("g:a", "1.6.0"), ("g:deep", "1")))
        self.run_command("advisories", "--used")
        run.reset_mock()
        rows = self.stats_rows()
        self.assertIn("direct, not approved 1", rows)
        self.assertIn("direct, can't tell 0", rows)
        self.assertIn("maven 1 1 1", rows)
        self.assertIn(f"maven: transitive as of {depbook.today()}", rows)
        self.decide(DECISION.replace("~1.4.0", "~1.6.0"), "maven/g/a")
        self.assertIn("direct, not approved 0", self.stats_rows())  # by today's decisions
        self.file("build.gradle.kts", 'dependencies { implementation("g:a:2.0") }')
        self.assertIn("direct, not approved 1", self.stats_rows())  # what changed since isn't judged by the old answer
        run.assert_not_called()

    def test_gradle_does_not_run_before_its_plugins_are_approved(self):
        run = self.gradle_says(("library", "g:a", "1.4.1"))
        for text in (
            'id("com.evil") version "1"',
            'id("com.evil") version property("x")',
            'apply(from = "https://evil/x")',
        ):
            self.gradle_project()
            self.file("build.gradle.kts", text)
            code, output = self.run_command("audit")
            self.assertNotEqual(code, depbook.OK, text)
            self.assertIn("Gradle was not run", output, text)
            self.run_command("advisories", "--used")
        run.assert_not_called()
        self.run_command("audit", "--run-gradle", "--offline")
        run.assert_called_once_with(self.project.parent, True, [])

    def test_gradle_does_not_run_from_a_wrapper_nobody_can_trust(self):
        run = self.gradle_says(("library", "g:a", "1.4.1"))
        self.gradle_project()
        self.file("gradle/wrapper/gradle-wrapper.jar", "changed")
        code, output = self.run_command("audit")
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("is not the one of Gradle 9.9.4", output)
        self.sources["gradle-9.9.4-wrapper.jar.sha256"] = OSError("offline")
        self.assertIn("nobody could check gradle-wrapper.jar", self.run_command("audit")[1])
        self.gradle_project()
        self.file("gradle/wrapper/gradle-wrapper.properties", WRAPPER.splitlines()[0])
        self.assertIn("no distributionSha256Sum", self.run_command("audit")[1])
        run.assert_not_called()

    def test_gradle_gets_no_secrets(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "secret", "JAVA_HOME": "jdk", "REPO_PASSWORD": "needed"}):
            given = depbook.gradle_environment(["repo_password"])
        self.assertEqual(
            (given.get("GITHUB_TOKEN"), given["JAVA_HOME"], given["REPO_PASSWORD"]), (None, "jdk", "needed")
        )
        self.assertIn("PATH", {name.upper() for name in given})

    def test_without_gradle_the_unknown_versions_are_named(self):
        self.gradle_project()
        run = self.gradle_says()
        code, output = self.run_command("audit", "--no-gradle")
        self.assertEqual(code, depbook.OK)
        self.assertIn("Only Gradle knows the versions of: maven/g/a", output)
        run.assert_not_called()

    def test_a_gradle_that_fails_is_not_clean(self):
        self.gradle_project()
        self.gradle_says().side_effect = depbook.DepbookError("Gradle failed")
        self.assertEqual(self.run_command("audit")[0], depbook.UNSURE)

    def test_audit_goes_by_the_lock_file(self):
        self.decide()
        self.file("package.json", {"dependencies": {"a": "^1.4.0"}})
        code, output = self.run_command("audit")
        self.assertEqual(code, depbook.UNSURE)
        self.assertIn("no lock file says which version it is", output)
        self.file(
            "package-lock.json",
            {
                "packages": {
                    "node_modules/a": {"version": "1.4.2"},
                    "node_modules/b/node_modules/a": {"version": "0.9.0"},  # b's own
                    "node_modules/b": {"version": "3.0.0"},
                }
            },
        )
        self.assertEqual(self.run_command("audit"), (depbook.OK, "1 declared, 1 more come with them\n"))
        self.file("package-lock.json", {"packages": {"node_modules/a": {"version": "1.5.0"}}})
        self.assertIn(
            "NO     npm/a@1.5.0: Not approved: 1.5.0 is outside ~1.4.0 (package.json)", self.run_command("audit")[1]
        )

    def test_audit_ignores_what_it_is_told_to_and_says_what_is_unused(self):
        self.decide(name="npm/unused")
        self.file("package-lock.json", {"packages": {}})
        self.file("test/fixtures/package.json", {"dependencies": {"evil": "1.0.0"}})
        self.assertEqual(self.run_command("audit")[0], depbook.NO)
        self.run_command("config", "audit_ignore=test/fixtures")
        code, output = self.run_command("audit")
        self.assertEqual(code, depbook.OK)
        self.assertIn("nothing here uses it: npm/unused", output)

    def test_what_cannot_be_read_is_not_clean(self):
        for name, text in {"package.json": "{", "Pipfile": "", "setup.py": "setup(install_requires=['a'])"}.items():
            self.file(name, text)
            code, output = self.run_command("audit")
            self.assertEqual(code, depbook.UNSURE, name)
            self.assertIn(name, output)
            (self.project.parent / name).unlink()

    def test_steps_in_one_line(self):
        steps = "steps: [{ uses: o/x@main }, {name: y, uses: 'o/y@v1'}]\n  - { uses: o/z@v2, with: {a: b} } # c\n"
        self.file(".github/workflows/ci.yml", steps)
        self.assertEqual(self.declared(), {("github/o/x", "main"), ("github/o/y", "v1"), ("github/o/z", "v2")})

    def test_a_lock_file_that_takes_packages_from_elsewhere(self):
        for resolved, note in {
            "https://registry.npmjs.org/ms/-/ms-2.1.3.tgz": "",
            "https://evil.example/ms-2.1.3.tgz": "from evil.example: npm:ms",
            "https://registry.npmjs.org/other/-/other-2.1.3.tgz": "from registry.npmjs.org: npm:ms",
        }.items():
            self.file(
                "package-lock.json", {"packages": {"node_modules/ms": {"version": "2.1.3", "resolved": resolved}}}
            )
            notes = " ".join(depbook.judge_foreign(self.usage(), {})[1])
            self.assertIn(note, notes)
            self.assertEqual(bool(notes), bool(note), notes)
        self.file("package-lock.json", {"packages": {}})
        self.file("yarn.lock", 'ms@^2:\n  version "2.1.3"\n  resolved "https://evil.example/ms.tgz#1"\n')
        self.assertIn("from evil.example: npm:ms", depbook.judge_foreign(self.usage(), {})[1][0])
        self.run_command("config", "npm_urls=https://evil.example")
        self.assertIn(
            "ms", depbook.judge_foreign(self.usage(), {})[1][0]
        )  # the place is known, but not what lies there

    def test_a_library_with_several_versions(self):
        usage = depbook.Usage(self.project.parent)
        usage.declared, usage.gradle_ran = [depbook.Declared("maven/g/a", None, "build.gradle")], True
        usage.places = {("maven/g/a", "2.2"): {"y", "x"}, ("maven/g/a", "2.3"): {"z"}, ("maven/g/b", "1"): {"z"}}
        self.assertEqual(depbook.given_versions(usage), {"maven/g/a": {"2.2": ["x", "y"], "2.3": ["z"]}})

    def test_overrides_of_a_pnpm_workspace(self):
        text = "packages:\n  - a\noverrides:\n  # why\n  lodash: 4.17.20\n  '@s/a>b@1': \"2.0.0\" # x\ncatalog:\n  c: 1.0.0\n"
        self.file("pnpm-workspace.yaml", text)
        self.assertEqual(self.declared(), {("npm/lodash", "4.17.20"), ("npm/b", "2.0.0")})
        self.file("pnpm-workspace.yaml", "overrides:\n  a: &x\n    - b\n")
        self.assertIn("can't read the override - b", " ".join(self.usage().notes))

    def test_actions_are_pinned_by_commit(self):
        commit = "c" * 40  # where the canned tag v1.4.1 points
        self.decide(DECISION.replace("~1.4.0", f'v1", "{commit}'), "github/o/a")
        self.file(".github/workflows/ci.yml", f"steps:\n  - uses: ./local\n  - uses: o/a/sub@{commit}  # v1.4.1\n")
        self.assertEqual(self.run_command("audit")[0], depbook.OK)
        self.sources["o/a"] = [feed_advisory("GHSA-1", "< 1.6", name="o/a")]
        code, output = self.run_command("advisories", "--used")  # by the version in the comment
        self.assertEqual(code, depbook.NO)
        self.assertIn("github/o/a@1.4.1: 1", output.replace("@v", "@"))
        self.file(".github/workflows/ci.yml", "steps:\n  - uses: o/a@v1\n")
        self.assertIn("Not pinned", self.run_command("audit")[1])
        self.run_command("config", "pin_actions=false")
        self.assertEqual(self.run_command("audit")[0], depbook.OK)

    def test_advisories_on_everything_in_use(self):
        self.decide()
        self.file("package.json", {"dependencies": {"b": "^3.0.0"}})
        self.file(
            "package-lock.json",
            {"packages": {"node_modules/b": {"version": "3.0.0"}, "node_modules/a": {"version": "1.4.1"}}},
        )
        self.assertEqual(self.run_command("advisories", "--used")[0], depbook.OK)
        self.sources["https://api.osv.dev"] = [osv_advisory("GHSA-1")]
        code, output = self.run_command("advisories", "--used")
        self.assertEqual(code, depbook.NO)
        self.assertIn("npm/a@1.4.1: 1 (asked", output)
        self.assertNotIn("Advisories for npm/b", output)
        self.run_command("accept", "npm:a", "GHSA-1", "never called")
        self.assertEqual(self.run_command("advisories", "--used")[0], depbook.OK)
        self.sources["https://api.osv.dev"] = OSError("offline")
        self.assertEqual(self.run_command("advisories", "--used")[0], depbook.UNSURE)
