class Tax
  attr_reader :rates

  def rate(order, *codes, scale: 1, &block)
    base = case order.kind
           when :food then 6
           when :book, :paper then 12
           else 21
           end
    if order.export? && order.paid?
      return 0
    end
    base
  end

  def one(a) = a + 1

  def rates=(value)
    @rates ||= value
  end

  def self.label order, short
    text = if short
      "T"
    else
      "Tax"
    end
    return text unless order
    until text.length > 10 do
      text += "."
    end
    text
  end

  def report(order)
    order&.lines&.each do |line|
      next if line.nil?
      puts(line.total > 100 ? "large" : "small")
    end
    sql = <<~SQL
      select def x from orders
      end
    SQL
    begin
      run(sql)
    rescue IOError, EOFError => error
      retry while waiting?
    end
  end

  def shape(value)
    case value
    in { width:, height: } if width == height then "square"
    in [_, _] then "pair"
    else "other"
    end
  end

  class << self
    def ==(other)
      true
    end

    private def hidden; end
  end
end
