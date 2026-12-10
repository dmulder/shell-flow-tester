PODMAN ?= podman
IMAGE ?= localhost/shell-flow-tester:noble

.PHONY: all packages check image
all: packages

image:
	$(PODMAN) build -t $(IMAGE) -f Containerfile .

packages: image
	mkdir -p dist
	$(PODMAN) run --rm --userns=keep-id -v "$(CURDIR):/src:ro,Z" -v "$(CURDIR)/dist:/out:Z" $(IMAGE) \
		sh -ec 'mkdir /tmp/build; cp -R shell-flow-tester browser.py terminal_io.py wire.py lab.py page_text.py text_view.py debian /tmp/build/; cd /tmp/build; dpkg-buildpackage -us -uc -b; cp ../shell-flow-tester_*.deb /out/'

check: packages
	$(PODMAN) run --rm --init -v "$(CURDIR):/src:ro,Z" -v "$(CURDIR)/dist:/dist:ro,Z" $(IMAGE) \
		sh -ec 'version=$$(dpkg-parsechangelog -SVersion); dpkg -i "/dist/shell-flow-tester_$${version}_all.deb"; /usr/bin/python3 -B -m unittest discover -s tests -p "test_io.py"; /usr/bin/python3 -B tests/test_ssh.py'
