#!/usr/bin/perl
# „Läuft gerade“ von macOS auslesen (nur lesend) und als JSON ausgeben.
#
# Warum Perl? Seit macOS 15.4 beantwortet macOS diese Abfrage nur noch Apple-eigenen
# Programmen. Das mitgelieferte /usr/bin/perl zählt dazu und bringt eine Brücke zu
# Objective-C mit (Foundation.pm). Ändert Apple das, liefert dieses Skript
# {"ok":false,...} und sonos-tool fällt auf Spotify/Musik per AppleScript zurück.
#
# Aufruf: /usr/bin/perl nowplaying.pl <pfad-für-cover>
# Ausgabe: {"ok":true,"playing":1,"bundle":"com.apple.Safari","app":"Safari",
#           "title":"…","artist":"…","album":"…","cover":"<pfad>|","artwork_url":"…"}
use strict;
use warnings;
use Encode qw(decode);
use JSON::PP;

my $cover_path = shift @ARGV // "";
my %out = (ok => JSON::PP::false);

sub text {
    my $o = shift;
    return "" unless defined $o && $$o;
    my $s = $o->UTF8String();
    return defined $s ? decode("UTF-8", $s) : "";
}

eval {
    require Foundation;
    Foundation->import();
    my $bundle = NSBundle->bundleWithPath_("/System/Library/PrivateFrameworks/MediaRemote.framework");
    die "MediaRemote fehlt\n" unless $bundle && $$bundle && $bundle->load;
    no strict "refs";
    @{"MRNowPlayingRequest::ISA"} = ("PerlObjCBridge");
    use strict "refs";

    $out{playing} = MRNowPlayingRequest->localIsPlaying() ? JSON::PP::true : JSON::PP::false;

    my $path = MRNowPlayingRequest->localNowPlayingPlayerPath();
    if ($path && $$path) {
        my $client = $path->client();
        if ($client && $$client) {
            $out{bundle} = text($client->bundleIdentifier());
            $out{app} = text($client->displayName());
        }
    }

    my $item = MRNowPlayingRequest->localNowPlayingItem();
    if ($item && $$item) {
        my $m = $item->metadata();
        if ($m && $$m) {
            $out{title} = text($m->title());
            $out{artist} = text($m->trackArtistName());
            $out{album} = text($m->albumName());
            my $url = $m->artworkURL();
            $out{artwork_url} = ($url && $$url) ? text($url->absoluteString()) : "";
        }
        $out{cover} = "";
        if ($cover_path ne "") {
            my $art = $item->artwork();
            if ($art && $$art) {
                my $data = $art->imageData();
                if ($data && $$data && $data->length() > 0 && $data->writeToFile_atomically_($cover_path, 1)) {
                    $out{cover} = $cover_path;
                }
            }
        }
    }
    $out{ok} = JSON::PP::true;
    1;
} or do {
    my $err = $@ || "unbekannter Fehler";
    chomp $err;
    $out{error} = $err;
};

print JSON::PP->new->canonical->encode(\%out), "\n";
