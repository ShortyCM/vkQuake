/* Source-built Windows codec regression tests. SPDX-License-Identifier: GPL-3.0-only */
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ogg/ogg.h>
#include <vorbis/vorbisenc.h>
#define OV_EXCLUDE_STATIC_CALLBACKS
#include <vorbis/vorbisfile.h>
#include <opus/opus.h>
#include <opusfile.h>
#include <FLAC/stream_encoder.h>
#include <FLAC/stream_decoder.h>
#include <mpg123.h>
#include <xmp.h>
#include <SDL3/SDL.h>

#define CHECK(x)                                                  \
	do                                                            \
	{                                                             \
		if (!(x))                                                 \
		{                                                         \
			fprintf (stderr, "FAIL line %d: %s\n", __LINE__, #x); \
			exit (1);                                             \
		}                                                         \
	} while (0)
#define RATE 48000
#define PI	 3.14159265358979323846

static float tone (int sample)
{
	return (float)(0.3 * sin (2.0 * PI * 440.0 * sample / RATE));
}

static void pages (FILE *file, ogg_stream_state *stream)
{
	ogg_page page;
	while (ogg_stream_flush (stream, &page))
	{
		CHECK (fwrite (page.header, 1, (size_t)page.header_len, file) == (size_t)page.header_len);
		CHECK (fwrite (page.body, 1, (size_t)page.body_len, file) == (size_t)page.body_len);
	}
}

static void vorbis_test (const char *path)
{
	vorbis_info		 info;
	vorbis_comment	 comment;
	vorbis_dsp_state dsp;
	vorbis_block	 block;
	ogg_stream_state stream;
	ogg_packet		 packet, headers[3];
	vorbis_info_init (&info);
	CHECK (vorbis_encode_init_vbr (&info, 1, RATE, 0.4f) == 0);
	vorbis_comment_init (&comment);
	CHECK (vorbis_analysis_init (&dsp, &info) == 0);
	CHECK (vorbis_block_init (&dsp, &block) == 0);
	CHECK (ogg_stream_init (&stream, 123) == 0);
	FILE *file = fopen (path, "wb");
	CHECK (file != NULL);
	CHECK (vorbis_analysis_headerout (&dsp, &comment, &headers[0], &headers[1], &headers[2]) == 0);
	for (int i = 0; i < 3; ++i)
		CHECK (ogg_stream_packetin (&stream, &headers[i]) == 0);
	pages (file, &stream);
	for (int position = 0; position <= RATE;)
	{
		int count = RATE - position;
		if (count > 1024)
			count = 1024;
		if (count)
		{
			float **samples = vorbis_analysis_buffer (&dsp, count);
			for (int i = 0; i < count; ++i)
				samples[0][i] = tone (position + i);
		}
		CHECK (vorbis_analysis_wrote (&dsp, count) == 0);
		while (vorbis_analysis_blockout (&dsp, &block) == 1)
		{
			CHECK (vorbis_analysis (&block, NULL) == 0);
			CHECK (vorbis_bitrate_addblock (&block) == 0);
			while (vorbis_bitrate_flushpacket (&dsp, &packet))
			{
				CHECK (ogg_stream_packetin (&stream, &packet) == 0);
				pages (file, &stream);
			}
		}
		if (!count)
			break;
		position += count;
	}
	fclose (file);
	ogg_stream_clear (&stream);
	vorbis_block_clear (&block);
	vorbis_dsp_clear (&dsp);
	vorbis_comment_clear (&comment);
	vorbis_info_clear (&info);
	OggVorbis_File decoder;
	CHECK (ov_fopen (path, &decoder) == 0);
	float **samples;
	int		section;
	long	count;
	int		total = 0;
	double	energy = 0;
	while ((count = ov_read_float (&decoder, &samples, 1024, &section)) > 0)
	{
		total += (int)count;
		for (long i = 0; i < count; ++i)
			energy += fabs (samples[0][i]);
	}
	CHECK (count == 0 && total == RATE && energy > 1000);
	CHECK (ov_pcm_seek (&decoder, RATE / 2) == 0);
	CHECK (ov_read_float (&decoder, &samples, 1024, &section) > 0);
	ov_clear (&decoder);
	printf ("PASS Vorbis/Ogg: %d samples, seek, energy %.1f\n", total, energy);
}

static void opus_test (const char *path)
{
	int			 error;
	OpusEncoder *encoder = opus_encoder_create (RATE, 1, OPUS_APPLICATION_AUDIO, &error);
	CHECK (encoder && error == OPUS_OK);
	ogg_stream_state stream;
	CHECK (ogg_stream_init (&stream, 456) == 0);
	FILE *file = fopen (path, "wb");
	CHECK (file != NULL);
	unsigned char head[19] = {'O', 'p', 'u', 's', 'H', 'e', 'a', 'd', 1, 1, 0, 0, 0x80, 0xbb, 0, 0, 0, 0, 0};
	unsigned char tags[16] = {'O', 'p', 'u', 's', 'T', 'a', 'g', 's', 0, 0, 0, 0, 0, 0, 0, 0};
	ogg_packet	  packet = {0};
	packet.packet = head;
	packet.bytes = sizeof (head);
	packet.b_o_s = 1;
	CHECK (ogg_stream_packetin (&stream, &packet) == 0);
	pages (file, &stream);
	packet.packet = tags;
	packet.bytes = sizeof (tags);
	packet.b_o_s = 0;
	packet.packetno = 1;
	CHECK (ogg_stream_packetin (&stream, &packet) == 0);
	pages (file, &stream);
	float		  samples[960];
	unsigned char encoded[4096];
	for (int position = 0; position < RATE; position += 960)
	{
		for (int i = 0; i < 960; ++i)
			samples[i] = tone (position + i);
		int bytes = opus_encode_float (encoder, samples, 960, encoded, sizeof (encoded));
		CHECK (bytes > 0);
		packet.packet = encoded;
		packet.bytes = bytes;
		packet.granulepos = position + 960;
		packet.e_o_s = position + 960 == RATE;
		packet.packetno++;
		CHECK (ogg_stream_packetin (&stream, &packet) == 0);
		pages (file, &stream);
	}
	fclose (file);
	ogg_stream_clear (&stream);
	opus_encoder_destroy (encoder);
	OggOpusFile *decoder = op_open_file (path, &error);
	CHECK (decoder && error == 0);
	int	   total = 0, count;
	double energy = 0;
	while ((count = op_read_float (decoder, samples, 960, NULL)) > 0)
	{
		total += count;
		for (int i = 0; i < count; ++i)
			energy += fabs (samples[i]);
	}
	CHECK (count == 0 && total == RATE && energy > 1000);
	CHECK (op_pcm_seek (decoder, RATE / 2) == 0);
	CHECK (op_read_float (decoder, samples, 960, NULL) > 0);
	op_free (decoder);
	printf ("PASS Opus/Opusfile: %d samples, seek, energy %.1f\n", total, energy);
}

typedef struct
{
	int	   samples;
	double energy;
	int	   error;
} flac_result;
static FLAC__StreamDecoderWriteStatus
flac_write (const FLAC__StreamDecoder *decoder, const FLAC__Frame *frame, const FLAC__int32 *const buffers[], void *client)
{
	(void)decoder;
	flac_result *result = client;
	result->samples += (int)frame->header.blocksize;
	for (unsigned i = 0; i < frame->header.blocksize; ++i)
		result->energy += abs (buffers[0][i]);
	return FLAC__STREAM_DECODER_WRITE_STATUS_CONTINUE;
}
static void flac_error (const FLAC__StreamDecoder *decoder, FLAC__StreamDecoderErrorStatus status, void *client)
{
	(void)decoder;
	(void)status;
	((flac_result *)client)->error = 1;
}
static void flac_test (const char *path)
{
	FLAC__StreamEncoder *encoder = FLAC__stream_encoder_new ();
	CHECK (encoder != NULL);
	CHECK (FLAC__stream_encoder_set_channels (encoder, 1));
	CHECK (FLAC__stream_encoder_set_bits_per_sample (encoder, 16));
	CHECK (FLAC__stream_encoder_set_sample_rate (encoder, RATE));
	CHECK (FLAC__stream_encoder_init_file (encoder, path, NULL, NULL) == FLAC__STREAM_ENCODER_INIT_STATUS_OK);
	FLAC__int32 samples[960];
	for (int position = 0; position < RATE; position += 960)
	{
		for (int i = 0; i < 960; ++i)
			samples[i] = (FLAC__int32)(tone (position + i) * 30000);
		CHECK (FLAC__stream_encoder_process_interleaved (encoder, samples, 960));
	}
	CHECK (FLAC__stream_encoder_finish (encoder));
	FLAC__stream_encoder_delete (encoder);
	flac_result			 result = {0};
	FLAC__StreamDecoder *decoder = FLAC__stream_decoder_new ();
	CHECK (decoder != NULL);
	CHECK (FLAC__stream_decoder_init_file (decoder, path, flac_write, NULL, flac_error, &result) == FLAC__STREAM_DECODER_INIT_STATUS_OK);
	CHECK (FLAC__stream_decoder_process_until_end_of_stream (decoder));
	CHECK (result.samples == RATE && result.energy > 1000000 && !result.error);
	CHECK (FLAC__stream_decoder_seek_absolute (decoder, RATE / 2));
	CHECK (FLAC__stream_decoder_process_single (decoder));
	FLAC__stream_decoder_delete (decoder);
	printf ("PASS FLAC: lossless tone decode and seek\n");
}

static void mp3_test (const char *path)
{
	CHECK (mpg123_init () == MPG123_OK);
	mpg123_handle *decoder = mpg123_new (NULL, NULL);
	CHECK (decoder != NULL && mpg123_open (decoder, path) == MPG123_OK);
	long rate;
	int	 channels, encoding;
	CHECK (mpg123_getformat (decoder, &rate, &channels, &encoding) == MPG123_OK);
	CHECK (rate > 0 && channels > 0);
	CHECK (mpg123_format_none (decoder) == MPG123_OK);
	CHECK (mpg123_format (decoder, rate, channels, MPG123_ENC_SIGNED_16) == MPG123_OK);
	unsigned char buffer[8192];
	size_t		  bytes, total = 0;
	double		  energy = 0;
	int			  status;
	do
	{
		status = mpg123_read (decoder, buffer, sizeof (buffer), &bytes);
		total += bytes;
		const int16_t *samples = (const int16_t *)buffer;
		for (size_t i = 0; i < bytes / 2; ++i)
			energy += abs (samples[i]);
	} while (status == MPG123_OK || status == MPG123_NEW_FORMAT);
	CHECK (status == MPG123_DONE && total > 1000 && energy > 10000);
	CHECK (mpg123_seek (decoder, 0, SEEK_SET) == 0);
	mpg123_delete (decoder);
	mpg123_exit ();
	printf ("PASS mpg123: %zu decoded bytes, seek\n", total);
}

static void module_test (const char *path)
{
	unsigned char header[1084] = {0}, pattern[1024] = {0}, sample[64];
	memcpy (header, "vkQuake codec test", 18);
	header[43] = 32;
	header[45] = 64;
	header[49] = 32;
	header[950] = 1;
	memcpy (header + 1080, "M.K.", 4);
	pattern[0] = 1;
	pattern[1] = 0xac;
	pattern[2] = 0x10;
	for (int i = 0; i < 64; ++i)
		sample[i] = (unsigned char)(int8_t)(100 * sin (2.0 * PI * i / 64));
	FILE *file = fopen (path, "wb");
	CHECK (file != NULL);
	CHECK (fwrite (header, 1, sizeof (header), file) == sizeof (header));
	CHECK (fwrite (pattern, 1, sizeof (pattern), file) == sizeof (pattern));
	CHECK (fwrite (sample, 1, sizeof (sample), file) == sizeof (sample));
	fclose (file);
	xmp_context context = xmp_create_context ();
	CHECK (context != NULL);
	CHECK (xmp_load_module (context, path) == 0);
	CHECK (xmp_start_player (context, RATE, 0) == 0);
	int16_t output[4096];
	double	energy = 0;
	for (int block = 0; block < 24; ++block)
	{
		CHECK (xmp_play_buffer (context, output, sizeof (output), 1) == 0);
		for (int i = 0; i < 4096; ++i)
			energy += abs (output[i]);
	}
	CHECK (energy > 10000);
	xmp_end_player (context);
	xmp_release_module (context);
	xmp_free_context (context);
	printf ("PASS libxmp: generated ProTracker module decode\n");
}

int main (int argc, char **argv)
{
	CHECK (argc == 3);
	CHECK (SDL_GetVersion () == SDL_VERSION);
	char path[4096];
	snprintf (path, sizeof (path), "%s/tone.ogg", argv[2]);
	vorbis_test (path);
	snprintf (path, sizeof (path), "%s/tone.opus", argv[2]);
	opus_test (path);
	snprintf (path, sizeof (path), "%s/tone.flac", argv[2]);
	flac_test (path);
	mp3_test (argv[1]);
	snprintf (path, sizeof (path), "%s/tone.mod", argv[2]);
	module_test (path);
	printf ("PASS SDL3: version %d; all source-built codec regressions passed.\n", SDL_GetVersion ());
	return 0;
}
