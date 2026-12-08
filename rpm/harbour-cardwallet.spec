Name:       harbour-cardwallet
Summary:    Payment card details encrypted behind a PIN
Version:    0.2.0
Release:    1
Group:      Applications/Utilities
License:    PolyForm-Noncommercial-1.0.0
BuildArch:  noarch
URL:        https://github.com/jussirantala/harbour-cardwallet
Source0:    %{name}-%{version}.tar.gz
Requires:   sailfishsilica-qt5 >= 0.10.9
Requires:   libsailfishapp-launcher
Requires:   pyotherside-qml-plugin-python3-qt5 >= 1.4
Requires:   python3-gobject
BuildRequires: qt5-qttools-linguist

%description
Keep the number, expiry date, security code and name of your payment cards
in one file encrypted with AES-256-GCM, unlocked with a PIN (scrypt).
Add a card by holding it against the phone (NFC fills in the number and
expiry date) or by typing the details. Locks when it leaves the foreground.

%prep
%setup -q -n %{name}-%{version}

%build
# Compiled translations; sailfish-qml (libsailfishapp) loads
# /usr/share/%{name}/translations/%{name}-<locale>.qm for the system locale.
lrelease -silent translations/%{name}-fi.ts -qm translations/%{name}-fi.qm

%install
rm -rf %{buildroot}
install -d %{buildroot}%{_datadir}/%{name}/qml/pages %{buildroot}%{_datadir}/%{name}/qml/cover %{buildroot}%{_datadir}/%{name}/python
install -m 644 qml/harbour-cardwallet.qml %{buildroot}%{_datadir}/%{name}/qml/
install -m 644 qml/pages/*.qml %{buildroot}%{_datadir}/%{name}/qml/pages/
install -m 644 qml/cover/*.qml %{buildroot}%{_datadir}/%{name}/qml/cover/
install -m 644 python/*.py %{buildroot}%{_datadir}/%{name}/python/
install -D -m 644 translations/%{name}-fi.qm %{buildroot}%{_datadir}/%{name}/translations/%{name}-fi.qm
install -D -m 644 harbour-cardwallet.desktop %{buildroot}%{_datadir}/applications/%{name}.desktop
for s in 86 108 128 172; do
  install -D -m 644 icons/${s}x${s}/%{name}.png %{buildroot}%{_datadir}/icons/hicolor/${s}x${s}/apps/%{name}.png
done

%files
%defattr(-,root,root,-)
%{_datadir}/%{name}
%{_datadir}/applications/%{name}.desktop
%{_datadir}/icons/hicolor/*/apps/%{name}.png
