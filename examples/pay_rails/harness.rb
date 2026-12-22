require "json"
require "openssl"
require "timeout"
require "stringio"

unless ENV.fetch("RAILS_ENV") == "test" && ENV.fetch("DATABASE_URL").start_with?("sqlite3:/")
  abort "The Pay harness requires an explicit isolated SQLite test database."
end
key = ENV.fetch("STRIPE_PRIVATE_KEY")
abort "Only Stripe sandbox credentials are allowed." unless key.match?(/\A(?:sk|rk)_test_[a-zA-Z0-9_]{12,}\z/)

begin
  checkout = ENV.fetch("FAULTLINE_PAY_CHECKOUT")
  require "rails/all"
  require "pay"
  Pay.enabled_processors = [:stripe]
  require File.join(checkout, "test/dummy/config/environment")
  require "active_job/test_helper"
  require "rack/mock"
  Stripe.max_network_retries = 0
  Stripe.enable_telemetry = false
  Stripe.api_version = ENV.fetch("FAULTLINE_PAY_STRIPE_API_VERSION")
  Stripe.open_timeout = 5
  Stripe.read_timeout = 5
  input = JSON.parse(STDIN.read)
  calls = 0
  request_budget = input["action"] == "setup" ? 0 : 4
  Stripe::Instrumentation.subscribe(:request_begin) do |_event|
    raise "Stripe request budget exhausted" if calls >= request_budget
    calls += 1
  end
  result = case input.fetch("action")
  when "setup"
    raise "Database already initialized" unless ActiveRecord::Base.connection.data_sources.empty?
    ActiveRecord::Schema.verbose = false
    load File.join(checkout, "test/dummy/db/schema.rb")
    user = User.create!(email: "faultline-#{input.fetch('run_id')}@example.test")
    user.set_payment_processor(:stripe, processor_id: input.fetch("customer"))
    {customer_row_id: user.payment_processor.id}
  when "charge"
    customer = Pay::Stripe::Customer.find(input.fetch("customer_row_id"))
    charge = customer.charge(4999, payment_method: "pm_card_visa", payment_method_types: ["card"],
                             metadata: {faultline_pay_run: input.fetch("run_id")})
    intent = charge.payment_intent
    {payment_id: intent.respond_to?(:id) ? intent.id : intent}
  when "deliver"
    event = input.fetch("event")
    object = event.fetch("data").fetch("object")
    unless event["livemode"] == false && event["type"] == "payment_intent.succeeded" &&
           object["livemode"] == false && object["metadata"]["faultline_pay_run"] == input.fetch("run_id")
      raise "Expected a matching synthetic sandbox payment event"
    end
    raw = JSON.generate(event)
    epoch = Time.now.to_i
    digest = OpenSSL::HMAC.hexdigest("SHA256", ENV.fetch("STRIPE_SIGNING_SECRET"), "#{epoch}.#{raw}")
    # Exercise Pay's actual Rails endpoint and signature verification using a
    # throwaway local signing key. The original event came from Stripe's API.
    response = Rack::MockRequest.new(Rails.application).post(
      "/pay/webhooks/stripe", input: raw, "CONTENT_TYPE" => "application/json",
      "HTTP_STRIPE_SIGNATURE" => "t=#{epoch},v1=#{digest}"
    )
    adapter = ActiveJob::Base.queue_adapter
    raise "Expected one queued webhook job" unless adapter.enqueued_jobs.size == 1
    job = adapter.enqueued_jobs.first
    raise "Unexpected job" unless job.fetch(:job) == Pay::Webhooks::ProcessJob
    helper = Object.new.extend(ActiveJob::TestHelper)
    Timeout.timeout(15) { helper.perform_enqueued_jobs(only: Pay::Webhooks::ProcessJob) }
    {http_status: response.status, jobs_completed: adapter.performed_jobs.size,
     jobs_pending: adapter.enqueued_jobs.size + Pay::Webhook.count}
  else
    raise "Unknown harness action"
  end
  puts JSON.generate(result.merge(stripe_requests: calls))
rescue StandardError => e
  warn "Pay harness failed (#{e.class})"
  warn "Pay Stripe attempts: #{calls || 0}"
  if e.cause.is_a?(Stripe::StripeError)
    cause = e.cause
    warn "Stripe error: #{cause.class}, HTTP #{cause.http_status.to_i}, code #{cause.code.to_s[/\A[a-z0-9_]+\z/]}, param #{cause.respond_to?(:param) && cause.param.to_s[/\A[a-zA-Z0-9_.\[\]]+\z/]}"
    warn "Stripe rejected the requested API version" if cause.message.match?(/invalid.*stripe.*api version/i)
  end
  if ENV["FAULTLINE_PAY_DIAGNOSTICS"] == "1" && !e.is_a?(Stripe::StripeError)
    warn e.backtrace.first(8)
  end
  exit 1
end
